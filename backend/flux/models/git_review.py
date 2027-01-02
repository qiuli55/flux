"""Git 审阅提交（G2 不可变审阅记录 + G5 幂等回执）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class GitReview(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """一次「提交预览」冻结的全部证据，两端展示与提交都以此为准。

    记录创建后不可变：基线 HEAD、分支、各路径的预期 blob / 模式与测试批次
    都来自当时的事实；之后工作区再变，只会触发重新审阅（G3），不会改写本记录。
    """

    __tablename__ = "git_reviews"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), index=True)
    task_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), index=True)
    branch: Mapped[str] = mapped_column(String(256), default="")
    base_head: Mapped[str] = mapped_column(String(64))
    #: [{path, kind, blob, mode}]：预期 Git blob（delete 为 None）与文件模式
    files: Mapped[list] = mapped_column(JSON, default=list)
    #: 证据链：本次提交包含的提案 ID
    change_ids: Mapped[list] = mapped_column(JSON, default=list)
    test_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    test_exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 解析到的本地 worktree 根目录（创建时记录，避免之后落到别的仓库）
    workspace_root: Mapped[str] = mapped_column(String(1024), default="")

    def to_dict(self) -> dict[str, Any]:
        return {
            "review_id": str(self.id),
            "project_id": str(self.project_id),
            "task_id": str(self.task_id),
            "branch": self.branch,
            "base_head": self.base_head,
            "files": list(self.files or []),
            "change_ids": list(self.change_ids or []),
            "test_batch_id": self.test_batch_id,
            "test_exit_code": self.test_exit_code,
            "workspace_root": self.workspace_root,
            "created_at": _iso(self.created_at),
        }


class GitCommitReceipt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """提交回执：request_id / review_id 幂等；进程重启后仍可查询同一笔结果。"""

    __tablename__ = "git_commit_receipts"

    review_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), index=True)
    #: 幂等键：唯一，重复点击 / 双端同发命中同一行
    request_id: Mapped[str] = mapped_column(String(64), index=True, unique=True)
    #: committing / committed / rejected
    state: Mapped[str] = mapped_column(String(16), default="committing")
    #: commit-tree 在写引用前就能算出 sha，先记下来，崩溃恢复也能对上
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "review_id": str(self.review_id),
            "state": self.state,
            "commit_sha": self.commit_sha,
            "reason": self.reason,
            "created_at": _iso(self.created_at),
        }
