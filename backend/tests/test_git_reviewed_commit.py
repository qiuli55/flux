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
from flux.errors import ConflictError
from flux.models.git_review import GitCommitReceipt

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
        input=input,
        env={**os.environ, **GIT_ENV},
    )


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
    (path / "README.md").write_text("# demo\n", encoding="utf-8")
    (path / "src").mkdir()
    (path / "src" / "app.py").write_text("v1\n", encoding="utf-8")
    (path / "old").mkdir()
    (path / "old" / "gone.txt").write_text("bye\n", encoding="utf-8")
    (path / "docs").mkdir()
    (path / "docs" / "plan.md").write_text("plan\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-m", "chore: 初始化仓库")
    return path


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


async def _project_and_task(container: Container, repo: Path) -> tuple[uuid.UUID, uuid.UUID]:
    project = await container.brain.create_project(
        name="审阅提交项目", meta={"worktree": str(repo)}
    )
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
    if verification is not None:
        change = await container.proposal_repo.set_apply_result(
            change.id,
            status=VirtualChangeStatus.APPLIED,
            verification=verification,
        )
    return change


async def _three_changes(container: Container, repo: Path) -> tuple[uuid.UUID, uuid.UUID]:
    project_id, task_id = await _project_and_task(container, repo)
    (repo / "src" / "app.py").write_text("v2\n", encoding="utf-8")
    await _applied_change(
        container,
        project_id=project_id,
        task_id=task_id,
        file_path="src/app.py",
        original_content="v1\n",
        proposed_content="v2\n",
        verification={"batch_id": "batch-1", "exit_code": 0},
    )
    (repo / "src" / "new.py").write_text("print('new')\n", encoding="utf-8")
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
    (repo / "src" / "app.py").write_text("v2\n", encoding="utf-8")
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
    v2_blob = _run_git(repo, "hash-object", "--stdin", input="v2\n").stdout.strip()
    new_blob = _run_git(repo, "hash-object", "--stdin", input="print('new')\n").stdout.strip()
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

    (repo / "src" / "app.py").write_text("v2 + 手工改动\n", encoding="utf-8")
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
    (repo / "README.md").write_text("# demo\n暂存的无关改动\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    (repo / "docs" / "plan.md").write_text("plan\n未暂存的无关改动\n", encoding="utf-8")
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
    assert _stage_entry(repo, "src/app.py").split()[1] == _run_git(
        repo, "hash-object", "--stdin", input="v2\n"
    ).stdout.strip()


async def test_head_moved_after_review_rejects(
    apply_container: Container, workspace_root: Path
) -> None:
    repo = _repo(workspace_root)
    _, task_id = await _modify_only(apply_container, repo)
    preview = await apply_container.reviewed_commits.preview(str(task_id))

    (repo / "README.md").write_text("# demo\n用户的新提交\n", encoding="utf-8")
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
    other_sha = _run_git(
        repo, "hash-object", "-w", "--stdin", input="staged-other\n"
    ).stdout.strip()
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


def test_api_preview_commit_and_receipt(
    apply_client: TestClient, workspace_root: Path
) -> None:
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

    (repo / "src" / "app.py").write_text("v2\n", encoding="utf-8")
    container = apply_client.app.state.container

    async def _seed() -> None:
        await container.proposal_repo.create(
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

    asyncio.run(_seed())

    preview_response = apply_client.post(
        "/api/v1/git/review/preview", json={"task_id": task_id}
    )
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
    by_request = apply_client.get(
        "/api/v1/git/review/receipt", params={"request_id": "api-req-1"}
    )
    assert by_request.json()["data"]["commit_sha"] == receipt["commit_sha"]
    missing = apply_client.get(
        "/api/v1/git/review/receipt", params={"review_id": str(uuid.uuid4())}
    )
    assert missing.status_code == 200
    assert missing.json()["data"] is None
