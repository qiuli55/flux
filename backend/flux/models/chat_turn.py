"""Account settings and queued conversation turns."""

from __future__ import annotations

import uuid

from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ChatPreference(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "chat_preferences"

    account: Mapped[str] = mapped_column(String(128), unique=True)
    send_while_running: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int] = mapped_column(Integer)


class TaskTurn(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "task_turns"
    __table_args__ = (
        UniqueConstraint("task_id", "request_id", name="uq_task_turn_request"),
        UniqueConstraint("task_id", "position", name="uq_task_turn_position"),
    )

    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    request_id: Mapped[uuid.UUID] = mapped_column(Uuid())
    account: Mapped[str] = mapped_column(String(128))
    position: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    attachment_ids: Mapped[list[str]] = mapped_column(JSON)
    attachment_delivery: Mapped[str] = mapped_column(String(16))
    effective_mode: Mapped[str] = mapped_column(String(16))
    preferences_revision: Mapped[int] = mapped_column(Integer)
    observed_run_id: Mapped[str | None] = mapped_column(String(64))
    target_run_id: Mapped[str | None] = mapped_column(String(64))
    run_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    state: Mapped[str] = mapped_column(String(24), index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    reason: Mapped[str | None] = mapped_column(String(64))

    def receipt(self) -> dict:
        return {
            "turn_id": str(self.id),
            "request_id": str(self.request_id),
            "task_id": str(self.task_id),
            "content": self.content,
            "attachment_ids": self.attachment_ids,
            "attachment_delivery": self.attachment_delivery,
            "state": self.state,
            "effective_mode": self.effective_mode,
            "preferences_revision": self.preferences_revision,
            "position": self.position,
            "target_run_id": self.target_run_id,
            "run_id": self.run_id,
            "reason": self.reason,
            "revision": self.revision,
        }
