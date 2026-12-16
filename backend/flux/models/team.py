"""团队模式（一个对话允许多个子 Agent 协同）。

与 Supervisor（外部事件驱动的助理）不同：团队模式是**对话级**开关——
用户在某个对话里打开后，该对话的主 Agent 才被允许调用 `team.spawn`，
把可并行的子任务派给配置好的子 Agent（各自可指定 Agent 与模型），
子任务结果汇总回同一个对话，再由主 Agent 续写最终答复。

- `TeamSettings`：单行配置，子 Agent 池（agent + model + key）与并发上限。
- `TeamJob`：一次协同的记录（父对话 + 子任务快照 + 状态），供界面展示进度。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class TeamSettings(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """团队模式配置（singleton=1）。"""

    __tablename__ = "team_settings"

    singleton: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1", unique=True
    )
    #: 子 Agent 池：[{agent_id, model, key_id, label, enabled}]
    members: Mapped[list] = mapped_column(JSON, default=list)
    #: 同时在跑的子任务上限
    max_parallel: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4, server_default="4"
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "members": list(self.members or []),
            "max_parallel": self.max_parallel,
            "updated_at": _iso(self.updated_at),
        }


class TeamJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """一次团队协同：父对话里的一次 `team.spawn`。"""

    __tablename__ = "team_jobs"

    parent_task_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True, default="running")
    #: 子任务快照：[{task_id, agent_id, model, label, title}]
    members: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: 是否在子任务完成后自动追加一个 verifier 校验产出
    verify: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default="0"
    )
    #: 验证者给出的结论原文；否定结论（「不通过」开头）会把 job 标成 failed
    verdict: Mapped[str | None] = mapped_column(Text, nullable=True)

    def verdict_state(self) -> str:
        """复核结论四态：not_requested / inconclusive / passed / needs_changes。"""
        if not self.verify:
            return "not_requested"
        if self.verdict is None or not self.verdict.strip():
            return "inconclusive"
        return "needs_changes" if self.verdict.lstrip().startswith("不通过") else "passed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "parent_task_id": str(self.parent_task_id),
            "status": self.status,
            "members": list(self.members or []),
            "summary": self.summary,
            "finished_at": _iso(self.finished_at),
            "created_at": _iso(self.created_at),
            "verify": bool(self.verify),
            "verdict": self.verdict,
            "verdict_state": self.verdict_state(),
        }


class TeamMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Swarm 共享消息板：协调者 / 用户发给 worker 的广播或定向消息。

    定向 steer 时消息会随 followup 注入对应 worker 的下一轮；
    广播（target=all）则注入所有 worker。worker 之间不直接互发，
    需要交换的信息由主 Agent 汇总后通过消息板同步（与 Kimi Code swarm 的 Board 一致）。
    """

    __tablename__ = "team_messages"

    job_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), index=True)
    #: 发言者：coordinator（主 Agent）/ user（界面里的人）
    author: Mapped[str] = mapped_column(String(16), default="coordinator")
    #: 目标：all = 广播；否则为某个 member 的 task_id
    target: Mapped[str] = mapped_column(String(64), default="all")
    body: Mapped[str] = mapped_column(Text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "job_id": str(self.job_id),
            "author": self.author,
            "target": self.target,
            "body": self.body,
            "created_at": _iso(self.created_at),
        }
