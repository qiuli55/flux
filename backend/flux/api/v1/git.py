"""Git API（主规格 §17.6；实施计划 ⑨）。

暴露本地、可回退的 Git 操作：status / diff / branches / log / checkout /
stage / unstage / commit / fetch / pull / push / 删分支 / 仓库列表与克隆。

多仓库路由：所有端点接受可选的 `project_id`（查询参数或请求体）；缺省时沿用
服务端配置的工作区根（旧行为不变），给出时根目录只从该项目 `metadata.worktree`
→ `metadata.path` 解析，缺失或不可用直接报错，绝不回退到最近打开的目录。

安全边界：push 禁止 force 且必须显式 confirm=true；pull 遇到未提交改动拒绝
且不自动 stash；push/pull 无上游时拒绝；当前分支与 main/master 禁止删除。

按 `change_ids` 提交时，服务层会复验每条提案是否已 `applied`（已批准 + 已落盘 +
Apply 后测试通过，§7.6），否则报 `invalid_state_transition`。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Query

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.errors import ValidationError
from flux.schemas.api import (
    GitBranchDeleteRequest,
    GitCheckoutRequest,
    GitCloneRequest,
    GitCommitRequest,
    GitDiffRequest,
    GitPathsRequest,
    GitPushRequest,
    GitRemoteRequest,
    GitReviewCommitRequest,
    GitReviewPreviewRequest,
)

router = APIRouter(prefix="/git", tags=["git"])


def _merge_project_id(query_id: str | None, body_id: str | None) -> str | None:
    query = (query_id or "").strip()
    body = (body_id or "").strip()
    if query and body and query != body:
        raise ValidationError(
            "查询参数与请求体中的 project_id 不一致",
            details={"query_project_id": query, "body_project_id": body},
        )
    return body or query or None


async def _root_for(
    container: Container, query_id: str | None, body_id: str | None = None
) -> Path | None:
    project_id = _merge_project_id(query_id, body_id)
    if project_id is None:
        return None
    return await container.git_repos.resolve_root(project_id)


@router.get("/status")
async def git_status(
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    root = await _root_for(container, project_id)
    return ok((await container.git.status(workspace_root=root)).to_dict())


@router.post("/diff")
async def git_diff(
    payload: GitDiffRequest,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    root = await _root_for(container, project_id, payload.project_id)
    diff = await container.git.diff(
        payload.paths or None, staged=payload.staged, workspace_root=root
    )
    return ok(diff.to_dict())


@router.get("/branches")
async def git_branches(
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    root = await _root_for(container, project_id)
    return ok((await container.git.branches(workspace_root=root)).to_dict())


@router.post("/checkout")
async def git_checkout(
    payload: GitCheckoutRequest,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    root = await _root_for(container, project_id, payload.project_id)
    branches = await container.git.checkout(
        payload.target, create=payload.create, workspace_root=root
    )
    return ok(branches.to_dict())


@router.post("/stage")
async def git_stage(
    payload: GitPathsRequest,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    root = await _root_for(container, project_id, payload.project_id)
    status = await container.git.stage(payload.paths, workspace_root=root)
    return ok(status.to_dict())


@router.post("/unstage")
async def git_unstage(
    payload: GitPathsRequest,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    root = await _root_for(container, project_id, payload.project_id)
    status = await container.git.unstage(payload.paths, workspace_root=root)
    return ok(status.to_dict())


@router.post("/commit")
async def git_commit(
    payload: GitCommitRequest,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    root = await _root_for(container, project_id, payload.project_id)
    commit = await container.git.commit(
        payload.message,
        change_ids=payload.change_ids,
        paths=payload.paths,
        workspace_root=root,
    )
    return ok(commit.to_dict())


@router.get("/log")
async def git_log(
    project_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=200),
    path: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """最近提交列表（sha / 作者 / 时间 / 标题），可按工作区相对路径过滤。"""
    root = await _root_for(container, project_id)
    log = await container.git.log(limit=limit, path=path, workspace_root=root)
    return ok(log.to_dict())


@router.post("/fetch")
async def git_fetch(
    payload: GitRemoteRequest | None = None,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """只拉取远端引用（更新 remote-tracking refs），不改工作区与本地分支。"""
    root = await _root_for(container, project_id, payload.project_id if payload else None)
    result = await container.git.fetch(workspace_root=root)
    return ok(result.to_dict())


@router.post("/pull")
async def git_pull(
    payload: GitRemoteRequest | None = None,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """快进拉取当前分支上游；有未提交改动时拒绝且不自动 stash。"""
    root = await _root_for(container, project_id, payload.project_id if payload else None)
    result = await container.git.pull(workspace_root=root)
    return ok(result.to_dict())


@router.post("/push")
async def git_push(
    payload: GitPushRequest | None = None,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """推送当前分支：必须显式 confirm=true，禁止 force，无上游拒绝。"""
    root = await _root_for(container, project_id, payload.project_id if payload else None)
    result = await container.git.push(
        confirm=bool(payload.confirm) if payload else False,
        force=bool(payload.force) if payload else False,
        workspace_root=root,
    )
    return ok(result.to_dict())


@router.post("/branch/delete")
async def git_delete_branch(
    payload: GitBranchDeleteRequest,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """删除本地分支；当前分支与 main/master 受保护，拒绝删除。"""
    root = await _root_for(container, project_id, payload.project_id)
    branches = await container.git.delete_branch(payload.name, workspace_root=root)
    return ok(branches.to_dict())


@router.get("/repos")
async def git_repos(container: Container = Depends(get_container)) -> dict[str, object]:
    """可操作的仓库列表：本地已登记项目 + 已绑定 GitHub 账号下的仓库。"""
    items, meta = await container.git_repos.list_repos()
    return ok(items, metadata={"count": len(items), **meta})


@router.post("/repos/clone")
async def git_clone_repo(
    payload: GitCloneRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    """用已绑定 GitHub 凭据克隆仓库到工作区，并登记为 Project。"""
    result = await container.git_repos.clone_repo(
        owner=payload.owner, repo=payload.repo, branch=payload.branch
    )
    return ok(result)


@router.post("/review/preview")
async def git_review_preview(
    payload: GitReviewPreviewRequest,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """为任务已落盘的改动冻结一份不可变审阅记录（G1/G2）。"""
    del project_id
    return ok(await container.reviewed_commits.preview(payload.task_id))


@router.post("/review/commit")
async def git_review_commit(
    payload: GitReviewCommitRequest,
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """按审阅记录提交（G4/G5）：request_id / review_id 幂等。"""
    del project_id
    receipt = await container.reviewed_commits.confirm(
        review_id=payload.review_id, request_id=payload.request_id, message=payload.message
    )
    return ok(receipt)


@router.get("/review/receipt")
async def git_review_receipt(
    review_id: str | None = Query(default=None),
    request_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """按 review_id 或 request_id 查询提交回执；尚未提交返回 null。"""
    del project_id
    receipt = await container.reviewed_commits.receipt(
        review_id=review_id, request_id=request_id
    )
    return ok(receipt)
