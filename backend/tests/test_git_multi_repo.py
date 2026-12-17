"""多仓库路由、仓库列表、克隆与远端/分支操作（真实临时仓库，不 mock git）。"""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from flux.enums import VirtualChangeStatus

PREFIX = "/api/v1"

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Flux Test",
    "GIT_AUTHOR_EMAIL": "flux-test@example.com",
    "GIT_COMMITTER_NAME": "Flux Test",
    "GIT_COMMITTER_EMAIL": "flux-test@example.com",
}


def _run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        # 中文提交信息 / 文件名在 Windows 默认 locale（GBK）下解码会抛 UnicodeDecodeError，
        # 读取线程一崩 stdout 就是 None，断言变成 AttributeError。固定按 UTF-8 解码。
        encoding="utf-8",
        errors="replace",
        env={**os.environ, **GIT_ENV},
        check=False,
    )
    if check and completed.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} 失败：{completed.stderr}")
    return completed


def _git(cwd: Path, *args: str) -> str:
    return _run_git(cwd, *args).stdout


def _init_repo(path: Path, *, files: dict[str, str] | None = None) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Flux Test")
    _git(path, "config", "user.email", "flux-test@example.com")
    contents = {"README.md": "# demo\n", **(files or {})}
    for name, content in contents.items():
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "chore: 初始化仓库")
    return path


def _empty_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Flux Test")
    _git(path, "config", "user.email", "flux-test@example.com")
    return path


def _create_project(client: TestClient, *, name: str, meta: dict | None = None) -> str:
    response = client.post(f"{PREFIX}/projects", json={"name": name, "metadata": meta or {}})
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def _commit_file(repo: Path, path: str, content: str, message: str) -> str:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").strip()


def _init_origin(tmp_path: Path) -> tuple[Path, Path]:
    bare = tmp_path / "origin.git"
    bare.mkdir()
    _git(bare, "init", "--bare", "-b", "main")
    local = _init_repo(tmp_path / "local")
    _git(local, "remote", "add", "origin", str(bare))
    _git(local, "push", "-u", "origin", "main")
    return bare, local


# --- 多仓库路由 ---


def test_multi_repo_routing_isolates_projects(
    apply_client: TestClient, workspace_root: Path, tmp_path: Path
) -> None:
    # 默认工作区根也初始化成仓库，用来验证 project_id 不会回退到它
    _init_repo(workspace_root, files={"root.txt": "root\n"})
    repo_a = _init_repo(tmp_path / "repo-a", files={"a.txt": "a\n"})
    repo_b = _init_repo(tmp_path / "repo-b", files={"b.txt": "b\n"})
    project_a = _create_project(apply_client, name="仓库 A", meta={"worktree": str(repo_a)})
    project_b = _create_project(apply_client, name="仓库 B", meta={"path": str(repo_b)})
    project_none = _create_project(apply_client, name="未配置目录", meta={})

    (repo_a / "a.txt").write_text("a changed\n", encoding="utf-8")

    status_a = apply_client.get(f"{PREFIX}/git/status", params={"project_id": project_a})
    assert status_a.status_code == 200, status_a.text
    data_a = status_a.json()["data"]
    assert data_a["branch"] == "main"
    assert data_a["clean"] is False
    assert [item["path"] for item in data_a["files"]] == ["a.txt"]

    status_b = apply_client.get(f"{PREFIX}/git/status", params={"project_id": project_b})
    assert status_b.status_code == 200, status_b.text
    assert status_b.json()["data"]["clean"] is True

    # 请求体里的 project_id 同样生效
    diff_b = apply_client.post(f"{PREFIX}/git/diff", json={"project_id": project_b})
    assert diff_b.status_code == 200
    assert diff_b.json()["data"]["empty"] is True
    diff_a = apply_client.post(f"{PREFIX}/git/diff", json={"project_id": project_a})
    assert "a.txt" in diff_a.json()["data"]["text"]

    # 在 A 新建分支不影响 B
    created = apply_client.post(
        f"{PREFIX}/git/checkout",
        json={"target": "feat/only-a", "create": True, "project_id": project_a},
    )
    assert created.status_code == 200, created.text
    assert created.json()["data"]["current"] == "feat/only-a"
    branches_b = apply_client.get(
        f"{PREFIX}/git/branches", params={"project_id": project_b}
    ).json()["data"]
    assert branches_b["current"] == "main"
    assert branches_b["locals"] == ["main"]

    # POST 端点也接受查询参数 project_id
    staged = apply_client.post(
        f"{PREFIX}/git/stage",
        params={"project_id": project_a},
        json={"paths": ["a.txt"]},
    )
    assert staged.status_code == 200, staged.text
    assert staged.json()["data"]["files"][0]["staged"] is True

    # 缺省 project_id 保持旧行为：操作配置的工作区根
    root_status = apply_client.get(f"{PREFIX}/git/status")
    assert root_status.status_code == 200, root_status.text
    assert root_status.json()["data"]["branch"] == "main"
    assert root_status.json()["data"]["clean"] is True

    # 项目缺少 worktree/path 时明确报错，绝不回退到配置的工作区根
    missing = apply_client.get(f"{PREFIX}/git/status", params={"project_id": project_none})
    assert missing.status_code == 400
    assert missing.json()["code"] == "bad_request"
    assert missing.json()["data"]["reason"] == "no_workspace_root"
    assert "未配置本地工作目录" in missing.json()["message"]

    # 查询参数与请求体 project_id 冲突时拒绝
    mismatch = apply_client.post(
        f"{PREFIX}/git/diff",
        params={"project_id": project_a},
        json={"paths": [], "project_id": project_b},
    )
    assert mismatch.status_code == 422
    assert "不一致" in mismatch.json()["message"]

    # 不存在的项目
    unknown = apply_client.get(
        f"{PREFIX}/git/status",
        params={"project_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert unknown.status_code == 404


# --- 仓库列表 ---


def test_repos_list_local_only_when_github_unbound(
    apply_client: TestClient, tmp_path: Path
) -> None:
    clean_repo = _init_repo(tmp_path / "clean-repo")
    dirty_repo = _init_repo(tmp_path / "dirty-repo")
    (dirty_repo / "README.md").write_text("dirty\n", encoding="utf-8")
    plain_dir = tmp_path / "not-a-repo"
    plain_dir.mkdir()
    missing_dir = tmp_path / "missing-dir"

    clean_id = _create_project(apply_client, name="干净仓库", meta={"worktree": str(clean_repo)})
    dirty_id = _create_project(apply_client, name="脏仓库", meta={"path": str(dirty_repo)})
    plain_id = _create_project(apply_client, name="普通目录", meta={"worktree": str(plain_dir)})
    missing_id = _create_project(
        apply_client, name="目录不存在", meta={"worktree": str(missing_dir)}
    )
    # 没有 worktree/path 的项目不是本地仓库，不进入列表
    _create_project(apply_client, name="仅项目", meta={})

    github_status = apply_client.get(f"{PREFIX}/github/status").json()["data"]
    assert github_status["logged_in"] is False

    response = apply_client.get(f"{PREFIX}/git/repos")
    assert response.status_code == 200, response.text
    payload = response.json()
    items = payload["data"]
    meta = payload["metadata"]
    assert meta["github_connected"] is False
    assert meta["count"] == 4
    assert all(item["source"] == "local" for item in items)

    by_id = {item["project_id"]: item for item in items}
    assert set(by_id) == {clean_id, dirty_id, plain_id, missing_id}

    clean = by_id[clean_id]
    assert clean["name"] == "干净仓库"
    assert clean["path"] == str(clean_repo.resolve())
    assert clean["branch"] == "main"
    assert clean["has_uncommitted_changes"] is False
    assert clean["can_open"] is True
    assert clean["reason"] is None

    dirty = by_id[dirty_id]
    assert dirty["branch"] == "main"
    assert dirty["has_uncommitted_changes"] is True
    assert dirty["can_open"] is True

    plain = by_id[plain_id]
    assert plain["can_open"] is False
    assert plain["branch"] is None
    assert plain["has_uncommitted_changes"] is None
    assert "缺少 .git" in (plain["reason"] or "")

    missing = by_id[missing_id]
    assert missing["can_open"] is False
    assert missing["branch"] is None
    assert "不存在或不是目录" in (missing["reason"] or "")


# --- 克隆守卫 ---


def test_clone_rejects_existing_target_and_unbound_github(
    apply_client: TestClient, workspace_root: Path
) -> None:
    non_empty = workspace_root / "notes"
    non_empty.mkdir()
    (non_empty / "keep.txt").write_text("keep\n", encoding="utf-8")

    existing = apply_client.post(
        f"{PREFIX}/git/repos/clone", json={"owner": "octocat", "repo": "notes"}
    )
    assert existing.status_code == 409
    body = existing.json()
    assert body["code"] == "conflict"
    assert body["data"]["reason"] == "directory_exists"
    assert "已存在" in body["message"]
    assert (non_empty / "keep.txt").read_text(encoding="utf-8") == "keep\n"

    empty_dir = workspace_root / "empty-target"
    empty_dir.mkdir()
    existing_empty = apply_client.post(
        f"{PREFIX}/git/repos/clone", json={"owner": "octocat", "repo": "empty-target"}
    )
    assert existing_empty.status_code == 409
    assert existing_empty.json()["data"]["reason"] == "directory_exists"

    invalid = apply_client.post(
        f"{PREFIX}/git/repos/clone", json={"owner": "octocat", "repo": "../evil"}
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "validation_error"

    unbound = apply_client.post(
        f"{PREFIX}/git/repos/clone", json={"owner": "octocat", "repo": "fresh"}
    )
    assert unbound.status_code == 503
    assert unbound.json()["code"] == "configuration_error"
    assert "尚未连接 GitHub" in unbound.json()["message"]
    assert not (workspace_root / "fresh").exists()


# --- log ---


def test_log_lists_recent_commits_and_filters_by_path(
    apply_client: TestClient, tmp_path: Path
) -> None:
    repo = _init_repo(tmp_path / "log-repo")
    _commit_file(repo, "a.txt", "a\n", "feat: 添加 a")
    _commit_file(repo, "sub/b.txt", "b\n", "feat: 添加 b")
    project_id = _create_project(apply_client, name="日志仓库", meta={"worktree": str(repo)})

    response = apply_client.get(f"{PREFIX}/git/log", params={"project_id": project_id, "limit": 2})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    entries = data["entries"]
    assert [entry["subject"] for entry in entries] == ["feat: 添加 b", "feat: 添加 a"]
    assert data["limit"] == 2
    newest = entries[0]
    assert len(newest["sha"]) == 40
    assert newest["short_sha"] == newest["sha"][:7]
    assert newest["author"] == "Flux Test"
    assert newest["date"]

    filtered = apply_client.get(
        f"{PREFIX}/git/log", params={"project_id": project_id, "path": "a.txt"}
    )
    assert filtered.status_code == 200, filtered.text
    subjects = [entry["subject"] for entry in filtered.json()["data"]["entries"]]
    assert subjects == ["feat: 添加 a"]

    escaped = apply_client.get(
        f"{PREFIX}/git/log", params={"project_id": project_id, "path": "../etc"}
    )
    assert escaped.status_code == 422

    empty_repo = _empty_repo(tmp_path / "empty-log-repo")
    empty_id = _create_project(apply_client, name="空仓库", meta={"worktree": str(empty_repo)})
    empty = apply_client.get(f"{PREFIX}/git/log", params={"project_id": empty_id})
    assert empty.status_code == 200, empty.text
    assert empty.json()["data"]["entries"] == []


# --- fetch / pull / push ---


def test_fetch_pull_push_and_guards(apply_client: TestClient, tmp_path: Path) -> None:
    bare, local = _init_origin(tmp_path)
    project_id = _create_project(apply_client, name="本地仓库", meta={"worktree": str(local)})

    other = tmp_path / "other"
    _git(tmp_path, "clone", str(bare), str(other))
    _git(other, "config", "user.name", "Flux Test")
    _git(other, "config", "user.email", "flux-test@example.com")
    other_head = _commit_file(other, "README.md", "# demo\n来自 other 的更新\n", "feat: other 更新")
    _git(other, "push", "origin", "main")

    local_head = _git(local, "rev-parse", "HEAD").strip()

    fetched = apply_client.post(f"{PREFIX}/git/fetch", params={"project_id": project_id})
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["data"]["action"] == "fetch"
    assert _git(local, "rev-parse", "origin/main").strip() == other_head
    # fetch 不改本地 HEAD 与工作区
    assert _git(local, "rev-parse", "HEAD").strip() == local_head
    assert (local / "README.md").read_text(encoding="utf-8") == "# demo\n"

    # 工作区有未提交改动时 pull 拒绝，不自动 stash
    (local / "README.md").write_text("# demo\n本地未提交\n", encoding="utf-8")
    dirty_pull = apply_client.post(f"{PREFIX}/git/pull", json={"project_id": project_id})
    assert dirty_pull.status_code == 409
    assert dirty_pull.json()["code"] == "conflict"
    assert dirty_pull.json()["data"]["reason"] == "dirty_worktree"
    assert _git(local, "rev-parse", "HEAD").strip() == local_head
    assert (local / "README.md").read_text(encoding="utf-8") == "# demo\n本地未提交\n"

    _git(local, "checkout", "--", "README.md")
    pulled = apply_client.post(f"{PREFIX}/git/pull", json={"project_id": project_id})
    assert pulled.status_code == 200, pulled.text
    assert pulled.json()["data"]["action"] == "pull"
    assert _git(local, "rev-parse", "HEAD").strip() == other_head
    assert "来自 other 的更新" in (local / "README.md").read_text(encoding="utf-8")

    branches = apply_client.get(f"{PREFIX}/git/branches", params={"project_id": project_id}).json()[
        "data"
    ]
    by_name = {item["name"]: item for item in branches["branches"]}
    assert by_name["main"]["upstream"] == "origin/main"
    assert by_name["main"]["ahead"] == 0
    assert by_name["main"]["behind"] == 0

    # 新建分支没有上游：push 拒绝并提示先设置上游
    apply_client.post(
        f"{PREFIX}/git/checkout",
        json={"target": "feature/no-upstream", "create": True, "project_id": project_id},
    )
    no_upstream = apply_client.post(
        f"{PREFIX}/git/push", json={"confirm": True, "project_id": project_id}
    )
    assert no_upstream.status_code == 409
    assert no_upstream.json()["data"]["reason"] == "no_upstream"
    assert "未设置上游分支" in no_upstream.json()["message"]

    branches_feature = apply_client.get(
        f"{PREFIX}/git/branches", params={"project_id": project_id}
    ).json()["data"]
    feature = {item["name"]: item for item in branches_feature["branches"]}["feature/no-upstream"]
    assert feature["upstream"] is None
    assert feature["ahead"] is None
    assert feature["behind"] is None

    # 回到 main 做一个本地提交；查看 ahead=1
    apply_client.post(
        f"{PREFIX}/git/checkout",
        json={"target": "main", "project_id": project_id},
    )
    local_new_head = _commit_file(local, "local.txt", "local\n", "feat: 本地提交")
    branches_ahead = apply_client.get(
        f"{PREFIX}/git/branches", params={"project_id": project_id}
    ).json()["data"]
    main_info = {item["name"]: item for item in branches_ahead["branches"]}["main"]
    assert main_info["upstream"] == "origin/main"
    assert main_info["ahead"] == 1
    assert main_info["behind"] == 0

    # 没有 confirm 拒绝
    missing_confirm = apply_client.post(f"{PREFIX}/git/push", json={"project_id": project_id})
    assert missing_confirm.status_code == 409
    assert missing_confirm.json()["data"]["reason"] == "confirm_required"
    assert _git(bare, "rev-parse", "refs/heads/main").strip() == other_head

    # force 一律拒绝
    force = apply_client.post(
        f"{PREFIX}/git/push",
        json={"confirm": True, "force": True, "project_id": project_id},
    )
    assert force.status_code == 422
    assert force.json()["data"]["reason"] == "force_not_allowed"
    assert _git(bare, "rev-parse", "refs/heads/main").strip() == other_head

    pushed = apply_client.post(
        f"{PREFIX}/git/push",
        params={"project_id": project_id},
        json={"confirm": True},
    )
    assert pushed.status_code == 200, pushed.text
    data = pushed.json()["data"]
    assert data["action"] == "push"
    assert data["branch"] == "main"
    assert data["upstream"] == "origin/main"
    assert _git(bare, "rev-parse", "refs/heads/main").strip() == local_new_head


# --- 删分支守卫 ---


def test_branch_delete_guards_and_success(apply_client: TestClient, tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "branch-repo")
    _git(repo, "branch", "feature/keep")
    _git(repo, "branch", "feature/drop")
    _git(repo, "branch", "master")
    project_id = _create_project(apply_client, name="分支仓库", meta={"worktree": str(repo)})

    protected = apply_client.post(
        f"{PREFIX}/git/branch/delete",
        json={"name": "main", "project_id": project_id},
    )
    assert protected.status_code == 409
    assert protected.json()["data"]["reason"] == "protected_branch"

    protected_master = apply_client.post(
        f"{PREFIX}/git/branch/delete",
        json={"name": "master", "project_id": project_id},
    )
    assert protected_master.status_code == 409
    assert protected_master.json()["data"]["reason"] == "protected_branch"

    apply_client.post(
        f"{PREFIX}/git/checkout",
        json={"target": "feature/keep", "project_id": project_id},
    )
    current = apply_client.post(
        f"{PREFIX}/git/branch/delete",
        json={"name": "feature/keep", "project_id": project_id},
    )
    assert current.status_code == 409
    assert current.json()["data"]["reason"] == "current_branch"

    option_like = apply_client.post(
        f"{PREFIX}/git/branch/delete",
        json={"name": "-D", "project_id": project_id},
    )
    assert option_like.status_code == 422
    assert option_like.json()["code"] == "validation_error"

    deleted = apply_client.post(
        f"{PREFIX}/git/branch/delete",
        json={"name": "feature/drop", "project_id": project_id},
    )
    assert deleted.status_code == 200, deleted.text
    data = deleted.json()["data"]
    assert data["current"] == "feature/keep"
    assert "feature/drop" not in data["locals"]
    assert "feature/drop" not in _git(repo, "branch", "--format=%(refname:short)")


# --- 带 project_id 的 change_ids 提交仍做内容复验 ---


def test_commit_with_project_id_revalidates_reviewed_content(
    apply_client: TestClient, tmp_path: Path
) -> None:
    repo = _init_repo(tmp_path / "commit-repo")
    project_id = _create_project(apply_client, name="提交仓库", meta={"worktree": str(repo)})
    (repo / "app").mkdir()
    (repo / "app" / "main.py").write_text("v2\n", encoding="utf-8")
    container = apply_client.app.state.container

    async def _seed() -> str:
        change = await container.proposal_repo.create(
            file_path="app/main.py",
            original_content="v1\n",
            proposed_content="v2\n",
            original_hash="hash",
            diff="",
            added_lines=1,
            removed_lines=1,
            hunks=1,
            project_id=uuid.UUID(project_id),
            status=VirtualChangeStatus.APPLIED,
        )
        return str(change.id)

    change_id = asyncio.run(_seed())

    # 审阅/落盘后文件又被手工改过：即便带了 project_id 也必须拒绝
    (repo / "app" / "main.py").write_text("v2 + 手工改动\n", encoding="utf-8")
    rejected = apply_client.post(
        f"{PREFIX}/git/commit",
        json={
            "message": "feat: 不该提交",
            "change_ids": [change_id],
            "project_id": project_id,
        },
    )
    assert rejected.status_code == 409
    assert rejected.json()["data"]["reason"] == "content_changed_after_review"
    assert _git(repo, "log", "-1", "--format=%s").strip() == "chore: 初始化仓库"

    (repo / "app" / "main.py").write_text("v2\n", encoding="utf-8")
    committed = apply_client.post(
        f"{PREFIX}/git/commit",
        json={
            "message": "feat: 项目内按变更提交",
            "change_ids": [change_id],
            "project_id": project_id,
        },
    )
    assert committed.status_code == 200, committed.text
    body = committed.json()["data"]
    assert body["files"] == ["app/main.py"]
    assert _git(repo, "log", "-1", "--format=%s").strip() == "feat: 项目内按变更提交"
