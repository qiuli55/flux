"""只读文件库（R7）：对话中用户上传、Agent 生成/投递的文档与媒体索引。

只记录路径与来源，不移动、不复制、不改源文件；源文件不在磁盘时由 API 标记 missing。
文件库不是创作成品库，也不能从文件库「新建创作」。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class FileLibraryEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "file_library"

    file_name: Mapped[str] = mapped_column(String(512), nullable=False)
    #: 磁盘绝对路径（只读记录，不复制）
    path: Mapped[str] = mapped_column(String(2048), nullable=False)
    mime: Mapped[str] = mapped_column(String(255), default="")
    #: pdf / office / image / audio / video
    kind: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    #: user_upload / agent_generated
    source: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    #: 关联对话
    task_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), index=True, nullable=True)
    #: 经手的执行 Agent（runtime 标识，例如 codex / dsh）
    agent: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    #: 最近一次见到该文件的时间（列表默认按它倒序）
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "file_name": self.file_name,
            "path": self.path,
            "mime": self.mime or "",
            "type": self.kind,
            "source": self.source,
            "task_id": str(self.task_id) if self.task_id else None,
            "agent": self.agent,
            "last_seen_at": self.last_seen_at.isoformat() if self.last_seen_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
