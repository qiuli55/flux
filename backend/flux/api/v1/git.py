"""Git API（主规格 §17.6；实施计划 ⑨）。

只暴露本地、可回退的 Git 操作：status / diff / branches / checkout / commit。
**没有 push、没有 force、没有 reset** —— 提交权与合并权始终在用户手里（§7 原则）。

按 `change_ids` 提交时，服务层会复验每条提案是否已 `applied`（已批准 + 已落盘 +
Apply 后测试通过，§7.6），否则报 `invalid_state_transition`。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.schemas.api import (
    GitCheckoutRequest,
    GitCommitRequest,
    GitDiffRequest,
    GitPathsRequest,
    GitReviewCommitRequest,
    GitReviewPreviewRequest,
)

router = APIRouter(prefix="/git", tags=["git"])


@router.get("/status")
async def git_status(container: Container = Depends(get_container)) -> dict[str, object]:
    return ok((await container.git.status()).to_dict())


@router.post("/diff")
async def git_diff(
    payload: GitDiffRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    diff = await container.git.diff(payload.paths or None, staged=payload.staged)
    return ok(diff.to_dict())


@router.get("/branches")
async def git_branches(container: Container = Depends(get_container)) -> dict[str, object]:
    return ok((await container.git.branches()).to_dict())


@router.post("/checkout")
async def git_checkout(
    payload: GitCheckoutRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    branches = await container.git.checkout(payload.target, create=payload.create)
    return ok(branches.to_dict())


@router.post("/stage")
async def git_stage(
    payload: GitPathsRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    status = await container.git.stage(payload.paths)
    return ok(status.to_dict())


@router.post("/unstage")
async def git_unstage(
    payload: GitPathsRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    status = await container.git.unstage(payload.paths)
    return ok(status.to_dict())


@router.post("/commit")
async def git_commit(
    payload: GitCommitRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    commit = await container.git.commit(
        payload.message, change_ids=payload.change_ids, paths=payload.paths
    )
    return ok(commit.to_dict())


@router.post("/review/preview")
async def git_review_preview(
    payload: GitReviewPreviewRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    """为任务已落盘的改动冻结一份不可变审阅记录（G1/G2）。"""
    return ok(await container.reviewed_commits.preview(payload.task_id))


@router.post("/review/commit")
async def git_review_commit(
    payload: GitReviewCommitRequest, container: Container = Depends(get_container)
) -> dict[str, object]:
    """按审阅记录提交（G4/G5）：request_id / review_id 幂等。"""
    receipt = await container.reviewed_commits.confirm(
        review_id=payload.review_id, request_id=payload.request_id, message=payload.message
    )
    return ok(receipt)


@router.get("/review/receipt")
async def git_review_receipt(
    review_id: str | None = Query(default=None),
    request_id: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """按 review_id 或 request_id 查询提交回执；尚未提交返回 null。"""
    receipt = await container.reviewed_commits.receipt(
        review_id=review_id, request_id=request_id
    )
    return ok(receipt)
