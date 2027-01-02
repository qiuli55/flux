"""按审阅记录提交（G1/G2/G4/G5）：真实临时仓库上的集成测试。

不 mock git：每个用例都在临时目录建真实仓库，构造已 applied 的提案后走
preview → confirm → receipt 全链路，断言提交树、HEAD、索引与工作区状态。
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from flux.container import Container
from flux.enums import VirtualChangeStatus
from flux.errors import BadRequestError, ConflictError
from flux.models.git_review import GitCommitReceipt
from flux.models.project import Project

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Flux Test",
    "GIT_AUTHOR_EMAIL": "flux-test@example.com",
    "GIT_COMMITTER_NAME": "Flux Test",
    "GIT_COMMITTER_EMAIL": "flux-test@example.com",
}


def _run_git(repo: Path, *args: str, input: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        input=input,
        env={**os.environ, **GIT_ENV},
    )


def _write(path: Path, text: str) -> None:
    """按字节落盘：`write_text` 在 Windows 会把 \\n 翻成 \\r\\n，审阅 blob 就对不上。"""
    path.write_bytes(text.encode("utf-8"))


def _git(repo: Path, *args: str) -> str:
    completed = _run_git(repo, *args)
    assert completed.returncode == 0, completed.stderr
    return completed.stdout


def _repo(path: Path) -> Path:
    """建一个已有一次提交的真实仓库（身份写进仓库本地配置）。"""
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "Flux Test")
    _git(path, "config", "user.email", "flux-test@example.com")
    # 审阅 blob 按原始字节计算，夹具里的仓库必须关掉换行转换，否则 Windows 上
    # core.autocrlf=true 会让工作区字节与 git 规范化后的 blob 不一致
    _git(path, "config", "core.autocrlf", "false")
    _write(path / "README.md", "# demo\n")
    (path / "src").mkdir()
    _write(path / "src" / "app.py", "v1\n")
    (path / "old").mkdir()
    _write(path / "old" / "gone.txt", "bye\n")
    (path / "docs").mkdir()
    _write(path / "docs" / "plan.md", "plan\n")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "chore: 初始化仓库")
    return path


def _hash_object(repo: Path, text: str) -> str:
    """`git hash-object --stdin` 的原始字节版本。

    用 bytes 走管道：`text=True` 的 `input=` 在 Windows 会把 `\\n` 翻成 `\\r\\n`，
    算出来的 blob 与审阅内容（按原字节）不一致。
    """
    completed = subprocess.run(
        ["git", "hash-object", "--stdin"],
        cwd=repo,
        capture_output=True,
        input=text.encode("utf-8"),
        env={**os.environ, **GIT_ENV},
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.decode("ascii").strip()


def _head(repo: Path) -> str:
    return _git(repo, "rev-parse", "HEAD").strip()


def _commit_count(repo: Path) -> int:
    return int(_git(repo, "rev-list", "--count", "HEAD").strip())


def _index_snapshot(repo: Path) -> str:
    return _git(repo, "ls-files", "--stage")


def _stage_entry(repo: Path, path: str) -> str:
    return _git(repo, "ls-files", "--stage", "--", path).strip()


def _diff_tree(repo: Path, sha: str) -> dict[str, str]:
    out = _git(repo, "diff-tree", "--no-commit-id", "--name-status", "-r", sha)
    result: dict[str, str] = {}
    for line in out.splitlines():
        status, path = line.split("\t", 1)
        result[path] = status
    return result


async def _project_and_task(
    container: Container, repo: Path | None, *, name: str = "审阅提交项目"
) -> tuple[uuid.UUID, uuid.UUID]:
    meta = {"worktree": str(repo)} if repo is not None else {}
    project = await container.brain.create_project(name=name, meta=meta)
    task = await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="按审阅记录提交",
        priority=0,
        project_id=project.id,
        agent_id=None,
    )
    return project.id, task.id


async def _applied_change(
    container: Container,
    *,
    project_id: uuid.UUID,
    task_id: uuid.UUID,
    file_path: str,
    original_content: str,
    proposed_content: str | None,
    kind: str = "modify",
    verification: dict | None = None,
):
    """写入一条 applied 提案；默认附带一条通过的测试证据（提交的前提）。"""
    evidence = verification if verification is not None else _passed_evidence()
    change = await container.proposal_repo.create(
        file_path=file_path,
        original_content=original_content,
        proposed_content=proposed_content,
        original_hash="hash",
        diff="",
        kind=kind,
        added_lines=1,
        removed_lines=1,
        hunks=1,
        project_id=project_id,
        task_id=task_id,
        status=VirtualChangeStatus.APPLIED,
    )
    return await container.proposal_repo.set_apply_result(
        change.id,
        status=VirtualChangeStatus.APPLIED,
        verification=evidence,
    )


def _passed_evidence(batch_id: str = "batch-1") -> dict:
    """与 `VirtualWorkspaceService._verification()` 结构一致的通过证据。"""
    return {
        "batch_id": batch_id,
        "status": "passed",
        "command": "pytest -q",
        "exit_code": 0,
        "timed_out": False,
        "output": "3 passed",
        "output_truncated": False,
    }


async def _three_changes(container: Container, repo: Path) -> tuple[uuid.UUID, uuid.UUID]:
    project_id, task_id = await _project_and_task(container, repo)
    _write(repo / "src" / "app.py", "v2\n")
    await _applied_change(
        container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
    )
    _write(repo / "src" / "new.py", "print('new')\n")
    await _applied_change(
        container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/new.py",
        original_content="",
        proposed_content="print('new')\n",
        kind="create",
    )
    (repo / "old" / "gone.txt").unlink()
    await _applied_change(
        container,
        project_id=project_id,
        task_id=task_id,
        file_path="old/gone.txt",
        original_content="bye\n",
        proposed_content=None,
        kind="delete",
    )
    return project_id, task_id


async def _modify_only(container: Container, repo: Path) -> tuple[uuid.UUID, uuid.UUID]:
    project_id, task_id = await _project_and_task(container, repo)
    _write(repo / "src" / "app.py", "v2\n")
    await _applied_change(
        container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
    )
    return project_id, task_id


async def test_commit_modify_create_delete_uses_reviewed_content(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _three_changes(apply_container, repo)
    base = _head(repo)

    preview = await apply_container.reviewed_commits.preview(str(task_id))

    assert preview["can_commit"] is True
    assert preview["reason"] is None
    assert preview["base_head"] == base
    assert preview["branch"] == "main"
    assert preview["test_batch_id"] == "batch-1"
    assert preview["test_exit_code"] == 0
    assert len(preview["change_ids"]) == 3
    by_path = {item["path"]: item for item in preview["files"]}
    v2_blob = _hash_object(repo, "v2\n")
    new_blob = _hash_object(repo, "print('new')\n")
    assert by_path["src/app.py"] == {
        "path": "src/app.py",
        "kind": "modify",
        "blob": v2_blob,
        "mode": "100644",
    }
    assert by_path["src/new.py"]["kind"] == "create"
    assert by_path["src/new.py"]["blob"] == new_blob
    assert by_path["old/gone.txt"]["kind"] == "delete"
    assert by_path["old/gone.txt"]["blob"] is None

    receipt = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="req-three-1",
        message="feat: 按审阅提交修改/新增/删除",
    )

    sha = receipt["commit_sha"]
    assert receipt["state"] == "committed"
    assert receipt["request_id"] == "req-three-1"
    assert len(sha) == 40
    assert _head(repo) == sha
    assert _git(repo, "rev-parse", f"{sha}^").strip() == base
    assert _git(repo, "log", "-1", "--format=%s").strip() == "feat: 按审阅提交修改/新增/删除"
    assert _diff_tree(repo, sha) == {
        "old/gone.txt": "D",
        "src/app.py": "M",
        "src/new.py": "A",
    }
    assert _git(repo, "show", f"{sha}:src/app.py") == "v2\n"
    assert _git(repo, "show", f"{sha}:src/new.py") == "print('new')\n"
    assert _run_git(repo, "cat-file", "-e", f"{sha}:old/gone.txt").returncode != 0
    # 工作区文件保持审阅内容；目标路径的真实索引与新 HEAD 一致
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == "v2\n"
    assert (repo / "src" / "new.py").read_text(encoding="utf-8") == "print('new')\n"
    assert not (repo / "old" / "gone.txt").exists()
    assert v2_blob in _stage_entry(repo, "src/app.py")
    assert new_blob in _stage_entry(repo, "src/new.py")
    assert _stage_entry(repo, "old/gone.txt") == ""
    assert _git(repo, "status", "--porcelain=v1") == ""


async def test_manual_edit_after_review_rejects_without_touching_repo(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))
    assert preview["can_commit"] is True

    _write(repo / "src" / "app.py", "v2 + 手工改动\n")
    head_before = _head(repo)
    index_before = _index_snapshot(repo)
    worktree_before = (repo / "src" / "app.py").read_bytes()
    count_before = _commit_count(repo)

    with pytest.raises(ConflictError) as excinfo:
        await apply_container.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-manual-edit",
            message="feat: 不该提交",
        )

    assert excinfo.value.details["reason"] == "content_changed_after_review"
    assert _head(repo) == head_before
    assert _index_snapshot(repo) == index_before
    assert (repo / "src" / "app.py").read_bytes() == worktree_before
    assert _commit_count(repo) == count_before
    stored = await apply_container.reviewed_commits.receipt(request_id="req-manual-edit")
    assert stored is not None
    assert stored["state"] == "rejected"
    assert stored["commit_sha"] is None
    assert "被改动" in (stored["reason"] or "")


async def test_unrelated_staged_and_unstaged_changes_preserved(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))

    # 审阅后：无关文件一个已暂存（README.md），一个仅工作区改动（docs/plan.md）
    _write(repo / "README.md", "# demo\n暂存的无关改动\n")
    _git(repo, "add", "README.md")
    _write(repo / "docs" / "plan.md", "plan\n未暂存的无关改动\n")
    staged_entry_before = _stage_entry(repo, "README.md")
    staged_blob = _git(repo, "rev-parse", ":README.md").strip()
    unstaged_index_before = _stage_entry(repo, "docs/plan.md")

    receipt = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="req-unrelated",
        message="feat: 只提交审阅过的路径",
    )

    sha = receipt["commit_sha"]
    assert _diff_tree(repo, sha) == {"src/app.py": "M"}
    assert _git(repo, "show", f"{sha}:README.md") == "# demo\n"
    assert _git(repo, "show", f"{sha}:docs/plan.md") == "plan\n"
    # 无关已暂存条目的索引内容与字节未变，仍是新 HEAD 之上的暂存改动
    assert _stage_entry(repo, "README.md") == staged_entry_before
    assert _git(repo, "rev-parse", ":README.md").strip() == staged_blob
    assert _git(repo, "show", ":README.md") == "# demo\n暂存的无关改动\n"
    # 无关未暂存文件：索引保持基线内容，工作区内容保留
    assert _stage_entry(repo, "docs/plan.md") == unstaged_index_before
    assert (repo / "docs" / "plan.md").read_text(encoding="utf-8") == "plan\n未暂存的无关改动\n"
    assert _git(repo, "diff", "--cached", "--name-only") == "README.md\n"
    assert _git(repo, "diff", "--name-only") == "docs/plan.md\n"
    # 目标路径在新 HEAD 与索引中一致
    assert _git(repo, "show", f"{sha}:src/app.py") == "v2\n"
    assert _stage_entry(repo, "src/app.py").split()[1] == _hash_object(repo, "v2\n")


async def test_head_moved_after_review_rejects(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))

    _write(repo / "README.md", "# demo\n用户的新提交\n")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "chore: 用户先提交了别的改动")
    moved_head = _head(repo)
    index_before = _index_snapshot(repo)
    worktree_before = (repo / "src" / "app.py").read_bytes()
    count_before = _commit_count(repo)

    with pytest.raises(ConflictError) as excinfo:
        await apply_container.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-head-moved",
            message="feat: 基线已过期",
        )

    assert excinfo.value.details["reason"] == "head_moved"
    assert excinfo.value.details["expected"] == preview["base_head"]
    assert excinfo.value.details["actual"] == moved_head
    assert _head(repo) == moved_head
    assert _index_snapshot(repo) == index_before
    assert (repo / "src" / "app.py").read_bytes() == worktree_before
    assert _commit_count(repo) == count_before


async def test_restaged_different_content_rejects(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))
    assert preview["can_commit"] is True

    # 工作区仍是审阅内容，但索引被换成另一份内容
    other_sha = _hash_object(repo, "staged-other\n")
    _git(repo, "update-index", "--cacheinfo", f"100644,{other_sha},src/app.py")
    assert (repo / "src" / "app.py").read_text(encoding="utf-8") == "v2\n"
    assert other_sha in _stage_entry(repo, "src/app.py")

    repreview = await apply_container.reviewed_commits.preview(str(task_id))
    assert repreview["can_commit"] is False
    assert "重新暂存" in (repreview["reason"] or "")

    head_before = _head(repo)
    index_before = _index_snapshot(repo)
    worktree_before = (repo / "src" / "app.py").read_bytes()
    count_before = _commit_count(repo)

    with pytest.raises(ConflictError) as excinfo:
        await apply_container.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-restaged",
            message="feat: 暂存区已被改动",
        )

    assert excinfo.value.details["reason"] == "staged_content_changed"
    assert _head(repo) == head_before
    assert _index_snapshot(repo) == index_before
    assert (repo / "src" / "app.py").read_bytes() == worktree_before
    assert _commit_count(repo) == count_before


async def test_repeat_same_request_id_returns_same_commit(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))

    first = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="req-repeat",
        message="feat: 重复点击幂等",
    )
    second = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="req-repeat",
        message="feat: 重复点击换了文案也不该新建提交",
    )

    assert second["commit_sha"] == first["commit_sha"]
    assert second["request_id"] == "req-repeat"
    assert second["state"] == "committed"
    assert _head(repo) == first["commit_sha"]
    assert _commit_count(repo) == 2


async def test_second_device_same_review_returns_same_commit(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))

    first = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="device-a-1",
        message="feat: 设备 A 提交",
    )
    second = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="device-b-1",
        message="feat: 设备 B 也点了提交",
    )

    assert second["state"] == "committed"
    assert second["commit_sha"] == first["commit_sha"]
    assert second["request_id"] == "device-b-1"
    assert second["review_id"] == first["review_id"]
    # 只多一个提交，且提交说明来自先落库的那次
    assert _commit_count(repo) == 2
    assert _head(repo) == first["commit_sha"]
    assert _git(repo, "log", "-1", "--format=%s").strip() == "feat: 设备 A 提交"
    # 两台设备的 request_id 都能查到同一 sha
    by_b = await apply_container.reviewed_commits.receipt(request_id="device-b-1")
    by_review = await apply_container.reviewed_commits.receipt(review_id=preview["review_id"])
    assert by_b is not None and by_b["commit_sha"] == first["commit_sha"]
    assert by_review is not None and by_review["state"] == "committed"
    assert by_review["commit_sha"] == first["commit_sha"]


async def test_new_service_instance_reads_committed_receipt(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))
    receipt = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="req-restart",
        message="feat: 重启后仍可查回执",
    )

    restarted = Container(apply_container.settings)
    try:
        by_review = await restarted.reviewed_commits.receipt(review_id=preview["review_id"])
        by_request = await restarted.reviewed_commits.receipt(request_id="req-restart")
    finally:
        await restarted.dispose()

    assert by_review is not None
    assert by_review["state"] == "committed"
    assert by_review["commit_sha"] == receipt["commit_sha"]
    assert by_request is not None
    assert by_request["state"] == "committed"
    assert by_request["commit_sha"] == receipt["commit_sha"]


async def test_committing_receipt_after_ref_write_reconciles_to_same_commit(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))
    receipt = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="req-crash",
        message="feat: 写引用后崩溃",
    )
    # 模拟写引用成功但回执保存前进程崩溃：库里停在 committing，commit_sha 已记下
    async with apply_container.session_factory() as session:
        row = await session.scalar(
            select(GitCommitReceipt).where(GitCommitReceipt.request_id == "req-crash")
        )
        assert row is not None
        row.state = "committing"
        await session.commit()

    restarted = Container(apply_container.settings)
    try:
        reconciled = await restarted.reviewed_commits.receipt(request_id="req-crash")
        again = await restarted.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-crash",
            message="feat: 写引用后崩溃",
        )
    finally:
        await restarted.dispose()

    assert reconciled is not None
    assert reconciled["state"] == "committed"
    assert reconciled["commit_sha"] == receipt["commit_sha"]
    assert again["state"] == "committed"
    assert again["commit_sha"] == receipt["commit_sha"]
    assert _head(repo) == receipt["commit_sha"]
    assert _commit_count(repo) == 2


async def test_committing_before_ref_write_resumes_same_commit(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))
    review = await apply_container.reviewed_commits._get_review(  # noqa: SLF001
        uuid.UUID(preview["review_id"])
    )
    plan = await asyncio.to_thread(
        apply_container.reviewed_commits._prepare_commit,  # noqa: SLF001
        review,
        "feat: 写引用前崩溃后恢复",
    )
    async with apply_container.session_factory() as session:
        session.add(
            GitCommitReceipt(
                id=uuid.uuid4(),
                review_id=review.id,
                request_id="req-before-ref",
                state="committing",
                commit_sha=plan.commit_sha,
            )
        )
        await session.commit()
    assert _head(repo) == preview["base_head"]
    assert _commit_count(repo) == 1

    receipt = await apply_container.reviewed_commits.confirm(
        review_id=preview["review_id"],
        request_id="req-before-ref",
        message="feat: 写引用前崩溃后恢复",
    )

    assert receipt["state"] == "committed"
    assert receipt["commit_sha"] == plan.commit_sha
    assert _head(repo) == plan.commit_sha
    assert _commit_count(repo) == 2


def test_api_preview_commit_and_receipt(apply_client: TestClient, workspace_root: Path) -> None:
    repo = _repo(workspace_root)
    project = apply_client.post(
        "/api/v1/projects",
        json={"name": "API 项目", "metadata": {"worktree": str(repo)}},
    )
    assert project.status_code == 200, project.text
    project_id = project.json()["data"]["id"]
    task = apply_client.post(
        "/api/v1/tasks",
        json={"description": "API 审阅提交", "project_id": project_id, "start": False},
    )
    assert task.status_code == 200, task.text
    task_id = task.json()["data"]["id"]

    _write(repo / "src" / "app.py", "v2\n")
    container = apply_client.app.state.container

    async def _seed() -> None:
        change = await container.proposal_repo.create(
            file_path="src/app.py",
            original_content="v1\n",
            proposed_content="v2\n",
            original_hash="hash",
            diff="",
            added_lines=1,
            removed_lines=1,
            hunks=1,
            project_id=uuid.UUID(project_id),
            task_id=uuid.UUID(task_id),
            status=VirtualChangeStatus.APPLIED,
        )
        await container.proposal_repo.set_apply_result(
            change.id,
            status=VirtualChangeStatus.APPLIED,
            verification=_passed_evidence(),
        )

    asyncio.run(_seed())

    preview_response = apply_client.post("/api/v1/git/review/preview", json={"task_id": task_id})
    assert preview_response.status_code == 200, preview_response.text
    payload = preview_response.json()
    assert payload["success"] is True and payload["code"] == "ok"
    preview = payload["data"]
    assert preview["can_commit"] is True

    commit_response = apply_client.post(
        "/api/v1/git/review/commit",
        json={
            "review_id": preview["review_id"],
            "request_id": "api-req-1",
            "message": "feat: API 按审阅提交",
        },
    )
    assert commit_response.status_code == 200, commit_response.text
    receipt = commit_response.json()["data"]
    assert receipt["state"] == "committed"
    assert receipt["commit_sha"] == _head(repo)

    repeat = apply_client.post(
        "/api/v1/git/review/commit",
        json={
            "review_id": preview["review_id"],
            "request_id": "api-req-1",
            "message": "feat: API 按审阅提交",
        },
    )
    assert repeat.status_code == 200, repeat.text
    assert repeat.json()["data"]["commit_sha"] == receipt["commit_sha"]

    fetched = apply_client.get(
        "/api/v1/git/review/receipt", params={"review_id": preview["review_id"]}
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["data"]["state"] == "committed"
    assert fetched.json()["data"]["commit_sha"] == receipt["commit_sha"]
    by_request = apply_client.get("/api/v1/git/review/receipt", params={"request_id": "api-req-1"})
    assert by_request.json()["data"]["commit_sha"] == receipt["commit_sha"]
    missing = apply_client.get(
        "/api/v1/git/review/receipt", params={"review_id": str(uuid.uuid4())}
    )
    assert missing.status_code == 200
    assert missing.json()["data"] is None


# --- 测试证据：缺证据 / 失败 / 超时都不得提交（P0） ---


def _repo_state(repo: Path) -> tuple[str, str, int]:
    """(HEAD, 索引快照, 提交数)：确认被拒后必须完全不变。"""
    return _head(repo), _index_snapshot(repo), _commit_count(repo)


async def test_missing_test_evidence_blocks_preview_and_confirm(
    apply_container: Container, workspace_root: Path
) -> None:
    """缺证据的提案：预览点名路径，确认抛 ConflictError 且仓库状态完全不变。"""
    repo = _repo(workspace_root)
    project_id, task_id = await _project_and_task(apply_container, repo)
    _write(repo / "src" / "app.py", "v2\n")
    await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
        verification={},
    )

    preview = await apply_container.reviewed_commits.preview(str(task_id))

    assert preview["can_commit"] is False
    assert "src/app.py" in (preview["reason"] or "")
    assert "测试证据" in (preview["reason"] or "")
    assert preview["test_batch_id"] is None
    # 缺证据时退出码必须保持 null，不能拿 0 兜底
    assert preview["test_exit_code"] is None

    head_before, index_before, count_before = _repo_state(repo)
    worktree_before = (repo / "src" / "app.py").read_bytes()

    with pytest.raises(ConflictError) as excinfo:
        await apply_container.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-no-evidence",
            message="feat: 缺测试证据不该提交",
        )

    assert excinfo.value.details["reason"] == "missing_test_evidence"
    assert "src/app.py" in excinfo.value.details["paths"]
    assert _repo_state(repo) == (head_before, index_before, count_before)
    assert (repo / "src" / "app.py").read_bytes() == worktree_before
    stored = await apply_container.reviewed_commits.receipt(request_id="req-no-evidence")
    assert stored is not None and stored["state"] == "rejected"
    assert stored["commit_sha"] is None


@pytest.mark.parametrize(
    "verification",
    [
        {"batch_id": "b-failed", "status": "failed", "exit_code": 1, "timed_out": False},
        {"batch_id": "b-exit", "status": "passed", "exit_code": 1, "timed_out": False},
        {"batch_id": "b-timeout", "status": "passed", "exit_code": 0, "timed_out": True},
        {"batch_id": "b-skipped", "status": "skipped"},
        {"status": "passed", "exit_code": 0, "timed_out": False},
    ],
    ids=["failed", "exit-code-1", "timed-out", "skipped", "no-batch-id"],
)
async def test_unusable_evidence_rejects_commit(
    apply_container: Container, workspace_root: Path, verification: dict
) -> None:
    """失败 / 退出码非 0 / 超时 / 跳过 / 无批次：预览不可提交，确认同样被拒。"""
    repo = _repo(workspace_root)
    project_id, task_id = await _project_and_task(apply_container, repo)
    _write(repo / "src" / "app.py", "v2\n")
    await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
        verification=verification,
    )

    preview = await apply_container.reviewed_commits.preview(str(task_id))

    assert preview["can_commit"] is False
    assert "src/app.py" in (preview["reason"] or "")
    assert preview["test_exit_code"] is None

    head_before, index_before, count_before = _repo_state(repo)
    with pytest.raises(ConflictError):
        await apply_container.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-bad-evidence",
            message="feat: 证据不可用",
        )
    assert _repo_state(repo) == (head_before, index_before, count_before)


async def test_evidence_must_come_from_the_selected_revision(
    apply_container: Container, workspace_root: Path
) -> None:
    """旧批次通过记录不能被新修订借用：本次选中的那条没有证据就必须拒绝。"""
    repo = _repo(workspace_root)
    project_id, task_id = await _project_and_task(apply_container, repo)
    # 第一条修订：v2，带通过证据
    _write(repo / "src" / "app.py", "v2\n")
    await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
        verification=_passed_evidence("batch-old"),
    )
    # 第二条修订（同路径、更新）：v3，但没有测试证据
    _write(repo / "src" / "app.py", "v3\n")
    await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v3\n",
        verification={},
    )

    preview = await apply_container.reviewed_commits.preview(str(task_id))

    # 两条都未提交的同路径提案：拒绝，且不借用旧批次
    assert preview["can_commit"] is False
    assert preview["test_batch_id"] is None
    assert preview["test_exit_code"] is None

    with pytest.raises(ConflictError):
        await apply_container.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-borrow-evidence",
            message="feat: 借用旧证据",
        )


# --- 同一文件连续两次提交（P0） ---


async def test_second_commit_same_file_uses_only_latest_revision(
    apply_container: Container, workspace_root: Path
) -> None:
    """v1 → v2 提交后改 v3：第二次预览只含一条 v3，两个提交相邻。"""
    repo = _repo(workspace_root)
    project_id, task_id = await _project_and_task(apply_container, repo)

    _write(repo / "src" / "app.py", "v2\n")
    first_change = await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
        verification=_passed_evidence("batch-1"),
    )
    first_preview = await apply_container.reviewed_commits.preview(str(task_id))
    assert first_preview["can_commit"] is True
    assert [item["path"] for item in first_preview["files"]] == ["src/app.py"]
    assert first_preview["change_ids"] == [str(first_change.id)]

    first_receipt = await apply_container.reviewed_commits.confirm(
        review_id=first_preview["review_id"],
        request_id="req-v2",
        message="feat: 第一次提交 v2",
    )
    commit1 = first_receipt["commit_sha"]
    assert first_receipt["state"] == "committed"
    assert _head(repo) == commit1

    # 同一任务第二次改同一文件：新提案 + 新通过批次
    _write(repo / "src" / "app.py", "v3\n")
    second_change = await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v2\n",
        proposed_content="v3\n",
        verification=_passed_evidence("batch-2"),
    )
    second_preview = await apply_container.reviewed_commits.preview(str(task_id))

    assert second_preview["can_commit"] is True, second_preview["reason"]
    assert second_preview["reason"] is None
    assert second_preview["base_head"] == commit1
    assert second_preview["change_ids"] == [str(second_change.id)]
    assert len(second_preview["files"]) == 1
    v3_blob = _hash_object(repo, "v3\n")
    assert second_preview["files"][0] == {
        "path": "src/app.py",
        "kind": "modify",
        "blob": v3_blob,
        "mode": "100644",
    }
    assert second_preview["test_batch_id"] == "batch-2"
    assert second_preview["test_exit_code"] == 0

    second_receipt = await apply_container.reviewed_commits.confirm(
        review_id=second_preview["review_id"],
        request_id="req-v3",
        message="feat: 第二次提交 v3",
    )
    commit2 = second_receipt["commit_sha"]
    assert second_receipt["state"] == "committed"
    assert _head(repo) == commit2
    assert _git(repo, "rev-parse", f"{commit2}^").strip() == commit1
    assert _commit_count(repo) == 3
    assert _git(repo, "show", f"{commit1}:src/app.py") == "v2\n"
    assert _git(repo, "show", f"{commit2}:src/app.py") == "v3\n"

    # 两个 request_id 重试各自返回原 SHA
    retry_first = await apply_container.reviewed_commits.confirm(
        review_id=first_preview["review_id"],
        request_id="req-v2",
        message="feat: 第一次提交 v2",
    )
    retry_second = await apply_container.reviewed_commits.confirm(
        review_id=second_preview["review_id"],
        request_id="req-v3",
        message="feat: 第二次提交 v3",
    )
    assert retry_first["commit_sha"] == commit1
    assert retry_second["commit_sha"] == commit2
    assert _commit_count(repo) == 3


async def test_two_uncommitted_revisions_for_same_path_still_reject(
    apply_container: Container, workspace_root: Path
) -> None:
    """同一路径两条都未提交的已应用提案：拒绝并提示合并 / 重新审阅，不静默挑一条。"""
    repo = _repo(workspace_root)
    project_id, task_id = await _project_and_task(apply_container, repo)
    _write(repo / "src" / "app.py", "v2\n")
    await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
        verification=_passed_evidence("batch-a"),
    )
    _write(repo / "src" / "app.py", "v3\n")
    await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v3\n",
        verification=_passed_evidence("batch-b"),
    )

    preview = await apply_container.reviewed_commits.preview(str(task_id))

    assert preview["can_commit"] is False
    assert "src/app.py" in (preview["reason"] or "")
    assert "重新审阅" in (preview["reason"] or "")
    head_before, index_before, count_before = _repo_state(repo)
    with pytest.raises(ConflictError):
        await apply_container.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-ambiguous",
            message="feat: 两条未提交修订",
        )
    assert _repo_state(repo) == (head_before, index_before, count_before)


# --- 项目目录解析与多仓库一致（P0） ---


async def test_project_without_worktree_does_not_fall_back_to_workspace_root(
    apply_container: Container, workspace_root: Path
) -> None:
    """项目没配 metadata.worktree/path：报 no_workspace_root，绝不回退全局工作目录。"""
    _repo(workspace_root)
    project_id, task_id = await _project_and_task(apply_container, None, name="未配目录的项目")
    _write(workspace_root / "src" / "app.py", "v2\n")
    await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
    )

    with pytest.raises(BadRequestError) as excinfo:
        await apply_container.reviewed_commits.preview(str(task_id))

    assert excinfo.value.details["reason"] == "no_workspace_root"
    assert "未配置本地工作目录" in excinfo.value.message


async def test_two_repos_with_same_path_resolve_to_their_own_root(
    apply_container: Container, workspace_root: Path
) -> None:
    """两个仓库各有同名文件：各自解析到自己的根，互不串。"""
    repo_a = _repo(workspace_root / "repo-a")
    repo_b = _repo(workspace_root / "repo-b")
    project_a, task_a = await _project_and_task(apply_container, repo_a, name="仓库 A")
    project_b, task_b = await _project_and_task(apply_container, repo_b, name="仓库 B")
    _write(repo_a / "src" / "app.py", "a-v2\n")
    _write(repo_b / "src" / "app.py", "b-v2\n")
    await _applied_change(
        apply_container,
        project_id=project_a,
        task_id=task_a,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="a-v2\n",
    )
    await _applied_change(
        apply_container,
        project_id=project_b,
        task_id=task_b,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="b-v2\n",
    )

    preview_a = await apply_container.reviewed_commits.preview(str(task_a))
    preview_b = await apply_container.reviewed_commits.preview(str(task_b))

    assert preview_a["can_commit"] is True, preview_a["reason"]
    assert preview_b["can_commit"] is True, preview_b["reason"]
    assert Path(preview_a["workspace_root"]) == repo_a.resolve()
    assert Path(preview_b["workspace_root"]) == repo_b.resolve()
    assert preview_a["files"][0]["blob"] != preview_b["files"][0]["blob"]

    receipt_a = await apply_container.reviewed_commits.confirm(
        review_id=preview_a["review_id"],
        request_id="req-repo-a",
        message="feat: 仓库 A 提交",
    )
    receipt_b = await apply_container.reviewed_commits.confirm(
        review_id=preview_b["review_id"],
        request_id="req-repo-b",
        message="feat: 仓库 B 提交",
    )
    assert _head(repo_a) == receipt_a["commit_sha"]
    assert _head(repo_b) == receipt_b["commit_sha"]
    assert _git(repo_a, "show", "HEAD:src/app.py") == "a-v2\n"
    assert _git(repo_b, "show", "HEAD:src/app.py") == "b-v2\n"


async def test_confirm_rejects_when_project_worktree_moved(
    apply_container: Container, workspace_root: Path
) -> None:
    """确认时重新核对项目 worktree：元数据被改到别处就拒绝，不写任何提交。"""
    repo = _repo(workspace_root / "repo-a")
    other = _repo(workspace_root / "repo-b")
    project_id, task_id = await _project_and_task(apply_container, repo)
    _write(repo / "src" / "app.py", "v2\n")
    await _applied_change(
        apply_container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
    )
    preview = await apply_container.reviewed_commits.preview(str(task_id))
    assert preview["can_commit"] is True

    async with apply_container.session_factory() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        project.meta = {**(project.meta or {}), "worktree": str(other)}
        await session.commit()

    head_before, index_before, count_before = _repo_state(repo)
    with pytest.raises(ConflictError) as excinfo:
        await apply_container.reviewed_commits.confirm(
            review_id=preview["review_id"],
            request_id="req-moved-worktree",
            message="feat: 项目目录已变化",
        )

    assert excinfo.value.details["reason"] == "workspace_root_changed"
    assert _repo_state(repo) == (head_before, index_before, count_before)
    assert _commit_count(other) == 1
