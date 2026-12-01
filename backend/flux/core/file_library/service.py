"""文件库索引与查询（R7）。

只记录路径与来源，不移动 / 不复制 / 不修改源文件；不是创作成品库，也不给 Agent 提供
检索工具。默认不索引仓库源码、普通文本 / 数据文件和压缩包。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.enums import FileLibraryKind, FileLibrarySource
from flux.errors import NotFoundError
from flux.logging import get_logger
from flux.models.file_library import FileLibraryEntry
from flux.models.task import Task

logger = get_logger(__name__)

#: 扩展名 → 文件库类型。只收录产品明确要索引的文档与媒体。
_KIND_BY_EXT: dict[str, str] = {
    # PDF
    "pdf": FileLibraryKind.PDF.value,
    # Office / 办公文档
    **{
        ext: FileLibraryKind.OFFICE.value
        for ext in (
            "doc",
            "docx",
            "xls",
            "xlsx",
            "ppt",
            "pptx",
            "odt",
            "ods",
            "odp",
            "rtf",
            "pages",
            "numbers",
            "key",
        )
    },
    # 图片
    **{
        ext: FileLibraryKind.IMAGE.value
        for ext in (
            "png",
            "jpg",
            "jpeg",
            "gif",
            "webp",
            "bmp",
            "heic",
            "heif",
            "svg",
            "tif",
            "tiff",
            "ico",
        )
    },
    # 音频
    **{
        ext: FileLibraryKind.AUDIO.value
        for ext in ("mp3", "wav", "m4a", "aac", "ogg", "flac", "opus", "amr")
    },
    # 视频
    **{
        ext: FileLibraryKind.VIDEO.value
        for ext in ("mp4", "mov", "m4v", "webm", "mkv", "avi", "3gp")
    },
}

#: 默认不索引（显式列出便于测试与排查；不在允许表里的扩展本来也不会进）。
_EXCLUDED_EXT: frozenset[str] = frozenset(
    {
        "zip",
        "tar",
        "gz",
        "tgz",
        "bz2",
        "xz",
        "7z",
        "rar",
        "md",
        "markdown",
        "txt",
        "csv",
        "tsv",
        "json",
        "py",
        "js",
        "ts",
        "tsx",
        "jsx",
        "go",
        "rs",
        "java",
        "kt",
        "c",
        "h",
        "cpp",
    }
)

#: 没有扩展名时的 MIME 兜底。
_MIME_KINDS: dict[str, str] = {
    "application/pdf": FileLibraryKind.PDF.value,
    "application/msword": FileLibraryKind.OFFICE.value,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (
        FileLibraryKind.OFFICE.value
    ),
    "application/vnd.ms-excel": FileLibraryKind.OFFICE.value,
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": (
        FileLibraryKind.OFFICE.value
    ),
    "application/vnd.ms-powerpoint": FileLibraryKind.OFFICE.value,
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": (
        FileLibraryKind.OFFICE.value
    ),
}


def _extension(name: str) -> str:
    return Path(str(name or "")).suffix.lower().lstrip(".")


def library_kind(name: str, mime: str = "") -> str | None:
    """返回文件库类型；不属于索引范围时返回 None。"""
    ext = _extension(name)
    if ext in _EXCLUDED_EXT:
        return None
    if ext in _KIND_BY_EXT:
        return _KIND_BY_EXT[ext]
    top = str(mime or "").split("/", 1)[0].strip().lower()
    if top in {"image", "audio", "video"}:
        return top
    if str(mime or "").strip().lower() in _MIME_KINDS:
        return _MIME_KINDS[str(mime).strip().lower()]
    return None


def is_library_file(name: str, mime: str = "") -> bool:
    """该文件名 / MIME 是否应进入只读文件库。"""
    return library_kind(name, mime) is not None


async def index_file(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    path: str | Path,
    name: str | None = None,
    mime: str = "",
    source: str,
    task_id: uuid.UUID | str | None = None,
    agent: str | None = None,
    seen_at: datetime | None = None,
) -> FileLibraryEntry | None:
    """索引一个已存在的文件；不属于索引范围时跳过（返回 None），不复制文件。"""
    target = Path(str(path)).expanduser()
    display = (name or target.name or "").strip()
    kind = library_kind(display, mime)
    if kind is None:
        return None
    task_uuid: uuid.UUID | None
    if isinstance(task_id, uuid.UUID):
        task_uuid = task_id
    elif task_id:
        try:
            task_uuid = uuid.UUID(str(task_id))
        except (ValueError, TypeError):
            task_uuid = None
    else:
        task_uuid = None
    row = FileLibraryEntry(
        file_name=display or target.name,
        path=str(target.resolve() if target.is_absolute() else target),
        mime=str(mime or ""),
        kind=kind,
        source=source
        if source in {s.value for s in FileLibrarySource}
        else FileLibrarySource.USER_UPLOAD.value,
        task_id=task_uuid,
        agent=(str(agent).strip() or None) if agent else None,
        last_seen_at=seen_at or datetime.now(timezone.utc),
    )
    async with session_factory() as session:
        session.add(row)
        await session.commit()
        await session.refresh(row)
    logger.info("file_library.index id=%s source=%s kind=%s", row.id, row.source, row.kind)
    return row


class FileLibraryService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def list(
        self,
        *,
        type: str | None = None,
        source: str | None = None,
        agent: str | None = None,
        q: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        statement = select(FileLibraryEntry, Task.description).outerjoin(
            Task, Task.id == FileLibraryEntry.task_id
        )
        if type:
            statement = statement.where(FileLibraryEntry.kind == type)
        if source:
            statement = statement.where(FileLibraryEntry.source == source)
        if agent:
            statement = statement.where(FileLibraryEntry.agent == agent)
        if since is not None:
            statement = statement.where(FileLibraryEntry.last_seen_at >= since)
        if until is not None:
            statement = statement.where(FileLibraryEntry.last_seen_at <= until)
        text = (q or "").strip()
        if text:
            statement = statement.where(
                or_(
                    FileLibraryEntry.file_name.contains(text),
                    FileLibraryEntry.path.contains(text),
                    Task.description.contains(text),
                )
            )
        statement = statement.order_by(
            FileLibraryEntry.last_seen_at.desc(), FileLibraryEntry.id.desc()
        ).limit(max(1, min(limit, 500)))
        async with self._session_factory() as session:
            rows = (await session.execute(statement)).all()
        return [self._view(row, task_description) for row, task_description in rows]

    async def get(self, entry_id: str | uuid.UUID) -> dict[str, Any]:
        key = _uuid(entry_id)
        async with self._session_factory() as session:
            row = await session.get(FileLibraryEntry, key)
            if row is None:
                raise NotFoundError(
                    f"文件库记录 {entry_id} 不存在", details={"file_id": str(entry_id)}
                )
            task = await session.get(Task, row.task_id) if row.task_id else None
            description = task.description if task is not None else None
        return self._view(row, description)

    async def resolve_path(self, entry_id: str | uuid.UUID) -> Path:
        record = await self.get(entry_id)
        if record["missing"]:
            raise NotFoundError(
                "源文件已不在磁盘上，无法预览。",
                code="file_missing",
                details={"file_id": record["id"], "path": record["path"]},
            )
        return Path(record["path"])

    @staticmethod
    def _view(row: FileLibraryEntry, task_description: str | None = None) -> dict[str, Any]:
        path = Path(row.path)
        missing = not path.is_file()
        data = row.to_dict()
        data.update(
            {
                "missing": missing,
                "missing_reason": (
                    "源文件已不在磁盘上；记录仍保留，但无法打开预览或在文件夹中显示。"
                    if missing
                    else None
                ),
                "task_title": (
                    (task_description or "").split("\n")[0].strip()[:80] or None
                    if task_description
                    else None
                ),
            }
        )
        return data


def _uuid(value: str | uuid.UUID) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise NotFoundError(f"文件库记录 {value} 不存在", details={"file_id": str(value)}) from exc


__all__ = ["FileLibraryService", "index_file", "is_library_file", "library_kind"]
