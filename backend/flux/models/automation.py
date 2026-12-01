"""自动化（R6）：定时 / 手动运行的独立任务。

一条自动化保存执行 Agent、提示词、工作目录、触发规则与权限模式；每次运行创建一条新的
独立任务（origin=automation），不复用上一次对话上下文。运行历史单独落
``automation_runs``，自动化软删后历史仍保留。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


def _iso(value: datetime | None) -> str | None:
    """SQLite 读回的时间可能不带 tzinfo；对外统一补成 UTC，避免前端比较 / 展示漂移。"""
    if value is None:
        return None
    aware = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return aware.isoformat()


class Automation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "automations"

    name: Mapped[str] = mapped_column(String(160), nullable=False)
    #: 执行 Agent 的 runtime 标识：codex / opencode / claude-code / dsh
    agent: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    #: 运行时作为任务工作区 / cwd；保存到自动化记录并在运行时真正传下去
    working_directory: Mapped[str] = mapped_column(String(1024), default="")
    #: scheduled / manual，见 flux.enums.AutomationTrigger
    trigger: Mapped[str] = mapped_column(String(16), index=True, nullable=False, default="manual")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: {"kind": "daily|weekdays|weekly", "time": "HH:MM", "weekday": 0-6}；manual 时可为空
    schedule: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    #: 创建时本机时区（IANA，例如 Asia/Shanghai），之后不偷偷改
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="UTC")
    #: plan / normal / full / unattended；每次运行不得超出该模式
    permission_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="normal", server_default="normal"
    )
    #: user / agent：agent 来源创建时受「创建定时任务」开关约束
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    created_by_agent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: 软删：列表不再出现，运行历史保留
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )

    def to_dict(self, *, latest_run: AutomationRun | None = None) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "agent": self.agent,
            "prompt": self.prompt,
            "working_directory": self.working_directory or "",
            "trigger": self.trigger,
            "enabled": bool(self.enabled),
            "schedule": self.schedule,
            "timezone": self.timezone,
            "permission_mode": self.permission_mode or "normal",
            "source": self.source,
            "created_by_agent": self.created_by_agent,
            "next_run_at": _iso(self.next_run_at),
            "last_run_at": _iso(self.last_run_at),
            "deleted_at": _iso(self.deleted_at),
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
            "latest_run": latest_run.to_dict() if latest_run is not None else None,
        }


class AutomationRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "automation_runs"

    automation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("automations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    #: running / succeeded / failed / cancelled / skipped
    status: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    #: 本次运行创建的独立任务；跳过时可能为空
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), index=True, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: 失败 / 跳过原因（中文）
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: manual / scheduled：本次是立即运行还是定时触发
    trigger: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "automation_id": str(self.automation_id),
            "status": self.status,
            "task_id": str(self.task_id) if self.task_id else None,
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
            "reason": self.reason,
            "trigger": self.trigger,
            "created_at": _iso(self.created_at),
        }
