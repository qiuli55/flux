"""只读文件库 API（R7）：列表 / 详情 / 预览；不提供 rename/delete/move/save-as。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.errors import BadRequestError

router = APIRouter(prefix="/file-library", tags=["file-library"])

_ALLOWED_TYPES = {"pdf", "office", "image", "audio", "video"}
_ALLOWED_SOURCES = {"user_upload", "agent_generated"}


def _parse_time(value: str | None, *, field: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BadRequestError(f"{field} 不是合法的时间：{value}", details={field: value}) from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


@router.get("")
async def list_file_library(
    type: str | None = None,
    source: str | None = None,
    agent: str | None = None,
    q: str | None = None,
    since: str | None = None,
    until: str | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """按最近见到时间倒序列出索引；支持类型 / 来源 / Agent / 关键字 / 时间筛选。"""
    if type and type not in _ALLOWED_TYPES:
        raise BadRequestError(
            f"type 只支持 {' / '.join(sorted(_ALLOWED_TYPES))}", details={"type": type}
        )
    if source and source not in _ALLOWED_SOURCES:
        raise BadRequestError(
            f"source 只支持 {' / '.join(sorted(_ALLOWED_SOURCES))}", details={"source": source}
        )
    items = await container.file_library.list(
        type=type,
        source=source,
        agent=agent,
        q=q,
        since=_parse_time(since, field="since"),
        until=_parse_time(until, field="until"),
        limit=limit,
    )
    return ok(items, metadata={"count": len(items)})


@router.get("/{entry_id}")
async def get_file_library_entry(
    entry_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """详情；源文件缺失时 missing=true 并带中文说明。"""
    return ok(await container.file_library.get(entry_id))


@router.get("/{entry_id}/preview")
async def preview_file_library_entry(
    entry_id: str, container: Container = Depends(get_container)
) -> FileResponse:
    """文件流：仅在文件存在且可预览时返回；缺失按 404 中文说明。"""
    path = await container.file_library.resolve_path(entry_id)
    record = await container.file_library.get(entry_id)
    return FileResponse(path, media_type=record.get("mime") or None)


__all__ = ["router"]
