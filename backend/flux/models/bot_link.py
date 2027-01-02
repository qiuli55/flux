"""Single-task authorization links from Flux to a Flux Bot private chat.

A link stores only an explicitly authorized task reference, a stable identity
binding and the latest minimal snapshot. Raw task content, project paths,
credentials, tool output and approval tokens never cross products.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

LINK_ACTIVE = "active"
LINK_REVOKED = "revoked"
LINK_EXPIRED = "expired"
LINK_STATES = frozenset({LINK_ACTIVE, LINK_REVOKED, LINK_EXPIRED})

SNAPSHOT_FIELDS = frozenset(
    {
        "status",
        "progress",
        "attention",
        "result_summary",
        "verification",
        "updated_at",
    }
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class FluxBotLink(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "flux_bot_links"
    __table_args__ = (
        UniqueConstraint("link_ref", name="uq_flux_bot_links_ref"),
        UniqueConstraint(
            "owner_id", "task_id", "target_node_id", name="uq_flux_bot_links_task_target"
        ),
        Index("ix_flux_bot_links_owner_updated", "owner_id", "updated_at"),
    )

    owner_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    link_ref: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    open_ref: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    target_node_id: Mapped[str] = mapped_column(String(128), nullable=False)
    target_chat_id: Mapped[str] = mapped_column(String(128), nullable=False)
    target_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    fields: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default=LINK_ACTIVE, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    source_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    invite_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    invite_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    claim_request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str | None] = mapped_column(String(128), nullable=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "link_ref": self.link_ref,
            "open_ref": self.open_ref,
            "task_id": str(self.task_id),
            "project_id": str(self.project_id) if self.project_id else None,
            "target_node_id": self.target_node_id,
            "target_chat_id": self.target_chat_id,
            "target_user_id": self.target_user_id,
            "fields": list(self.fields or []),
            "title": self.title,
            "summary": self.summary,
            "state": self.state,
            "revision": int(self.revision or 1),
            "source_revision": int(self.source_revision or 1),
            "snapshot": dict(self.snapshot or {}),
            "expires_at": _iso(self.expires_at),
            "claimed_at": _iso(self.claimed_at),
            "revoked_at": _iso(self.revoked_at),
            "revoked_reason": self.revoked_reason,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }


__all__ = [
    "LINK_ACTIVE",
    "LINK_EXPIRED",
    "LINK_REVOKED",
    "LINK_STATES",
    "SNAPSHOT_FIELDS",
    "FluxBotLink",
]
