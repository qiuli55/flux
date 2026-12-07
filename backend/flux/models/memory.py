"""三层记忆的持久化模型（批次② §4.2）。

只承载 User / Environment 两层：Project Memory 的底座是既有 `project_memory` 表
（Project Brain），不在这里复制一份。`layer` 的取值见 `flux.enums.MemoryLayer`。

`key` 只有平台维护的 Environment 条目使用（同一 key 幂等更新，平台升级时刷新内容）；
User 条目的 key 恒为 NULL——同一唯一约束下多个 NULL 互相不冲突，两类写入共用一张表。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class MemoryEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """一条被记住的结论（User / Environment 层）。"""

    __tablename__ = "memories"
    __table_args__ = (UniqueConstraint("layer", "key", name="uq_memories_layer_key"),)

    # 取值见 flux.enums.MemoryLayer（user / environment）
    layer: Mapped[str] = mapped_column(String(16), index=True)
    # 平台维护条目的稳定标识（如 runtime.proposal_required）；User 条目为 NULL
    key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content: Mapped[str] = mapped_column(Text)
    # 来源记录：这条记忆是"谁以什么方式"写的（user / platform），便于审计与清理
    source: Mapped[str] = mapped_column(String(64), default="", server_default="")
    # 过期时间（UTC）：NULL 表示不因时间失效；过期条目在读取时被排除、写入时被清理
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True, nullable=True
    )
    meta: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "layer": self.layer,
            "key": self.key,
            "content": self.content,
            "source": self.source,
            "metadata": self.meta or {},
            "expires_at": self.expires_at.isoformat() if self.expires_at is not None else None,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class ProjectMemoryNote(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """项目级结构化记忆笔记（Memory Notes 层，支撑主题化 Wiki 与 Grounded Dreaming）。

    每条笔记绑定所属项目、主题（topic）、类型（working_pattern / pitfall / decision /
    architecture / convention）、生命周期状态（candidate / verified / stale / superseded /
    archived）、原始证据引用（evidence_refs）、文件指纹锚点（anchors）以及冲突替代链
    （supersedes_id），同时记录注入/命中/按需取回计数以驱动晋升与淘汰。
    """

    __tablename__ = "project_memory_notes"

    project_id: Mapped[uuid.UUID] = mapped_column(Uuid, index=True)
    topic: Mapped[str] = mapped_column(
        String(64), index=True, default="general", server_default="general"
    )
    kind: Mapped[str] = mapped_column(String(24), index=True)
    title: Mapped[str] = mapped_column(String(160))
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(16), index=True, default="candidate", server_default="candidate"
    )
    promoted: Mapped[bool] = mapped_column(Boolean, index=True, default=False, server_default="0")
    source: Mapped[str] = mapped_column(String(64), default="agent", server_default="agent")
    evidence_refs: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    anchors: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True, nullable=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    fetch_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    injected_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "project_id": str(self.project_id),
            "topic": self.topic,
            "kind": self.kind,
            "title": self.title,
            "content": self.content,
            "status": self.status,
            "promoted": bool(self.promoted),
            "source": self.source,
            "evidence_refs": list(self.evidence_refs or []),
            "anchors": list(self.anchors or []),
            "supersedes_id": str(self.supersedes_id) if self.supersedes_id else None,
            "hit_count": int(self.hit_count or 0),
            "fetch_count": int(self.fetch_count or 0),
            "injected_count": int(self.injected_count or 0),
            "last_used_at": _iso(self.last_used_at),
            "metadata": dict(self.meta or {}),
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }
