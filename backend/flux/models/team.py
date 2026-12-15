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

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "parent_task_id": str(self.parent_task_id),
            "status": self.status,
            "members": list(self.members or []),
            "summary": self.summary,
            "finished_at": _iso(self.finished_at),
            "created_at": _iso(self.created_at),
        }
