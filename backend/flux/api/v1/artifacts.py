"""Artifacts API：对话产出的成品统一入口。

设计类产物不复制数据：id 形如 `design:<luma-id>`，列表与详情都实时读 Luma Studio。
页面 / 文档落在 Flux 自己的 artifacts 表里，带版本历史、资产库与钉选；设计稿的改名、
删除、导入仍在 `/designs` 下面，这里只负责"把它们摆进同一个产物列表"。

协议对齐 Claude Code 2.1.323：页面 / 文档是唯一两种可发布源类型，design 是只读投影；
版本号既是乐观锁也是当前版本号；每次写入追加历史快照；资产从属于产物。
"""

from __future__ import annotations

import base64
import binascii
import re
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Body, Depends, Query, Request, Response

from flux.api.deps import get_container, get_settings_dep
from flux.api.response import ok
from flux.api.v1.designs import design_client, load_design
from flux.config import Settings
from flux.container import Container
from flux.core.artifacts.content import ASSET_MAX_FILE_BYTES, TYPE_DESCRIPTIONS
from flux.core.artifacts.editable import apply_values, scan_page
from flux.core.attachment_store import save_upload
from flux.core.context.projection import redact_text
from flux.core.design_compile import compile_node
from flux.core.design_preview import find_chromium
from flux.core.page_thumbnail import (
    PreviewUnavailable,
    page_thumbnail_dir,
    page_thumbnail_url,
    render_page_thumbnail_png,
)
from flux.errors import (
    AIOSError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from flux.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/artifacts", tags=["artifacts"])

#: 设计工作室可达性 / 列表项快照的进程内缓存时长（秒）。
DESIGN_SNAPSHOT_TTL_SECONDS = 30.0
#: 列表专用的短超时：只探测可达性 / 拉列表，不能把列表拖到全局 60 秒。
DESIGN_SNAPSHOT_TIMEOUT_SECONDS = 2.0

DESIGN_PREFIX = "design:"
#: 本表能存的类型；design 是 Luma 的投影，创建仍走 /designs。
STORED_TYPES = {"page", "doc"}
ALL_TYPES = STORED_TYPES | {"design"}


class ThumbnailUnavailable(AIOSError):
    """本机没有可用的 Chromium 或截图失败；只在缩略图接口翻成 503。"""

    code = "thumbnail_unavailable"
    http_status = 503


#: 列表项与信封 metadata 的对外字段（OpenAPI 文档用；运行时仍返回原字典）。
_ARTIFACT_LIST_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "产物列表；page 项带 thumbnail_url，信封 metadata 带 design_available",
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"},
                        "code": {"type": "string"},
                        "message": {"type": "string"},
                        "data": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "type": {
                                        "type": "string",
                                        "enum": ["page", "doc", "design"],
                                    },
                                    "title": {"type": "string"},
                                    "version": {"type": "integer"},
                                    "thumbnail_url": {
                                        "type": "string",
                                        "description": (
                                            "仅 type=page 且本机有 Chromium 时出现；"
                                            "doc / design / 无 Chromium 时省略字段"
                                        ),
                                    },
                                },
                            },
                        },
                        "metadata": {
                            "type": "object",
                            "properties": {
                                "count": {"type": "integer"},
                                "total": {"type": "integer"},
                                "type": {"type": "string"},
                                "next_page_token": {"type": ["string", "null"]},
                                "design_available": {
                                    "type": "boolean",
                                    "description": "设计工作室可达为 true；失败 / 非 JSON 为 false",
                                },
                            },
                            "required": ["design_available"],
                        },
                    },
                }
            }
        },
    }
}

_EDITABLE_GET_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "description": "页面声明的可编辑项；未声明时 fields 为空数组",
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"},
                        "code": {"type": "string"},
                        "message": {"type": "string"},
                        "data": {
                            "type": "object",
                            "properties": {
                                "version": {"type": "integer"},
                                "fields": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "key": {"type": "string"},
                                            "label": {"type": "string"},
                                            "type": {
                                                "type": "string",
                                                "enum": ["text", "color", "image"],
                                            },
                                            "value": {"type": "string"},
                                            "max_length": {
                                                "type": "integer",
                                                "description": "text 字段的最大字符数",
                                            },
                                            "options": {
                                                "type": "array",
                                                "items": {"type": "string"},
                                                "description": "color 字段的可选色板",
                                            },
                                        },
                                        "required": ["key", "label", "type", "value"],
                                    },
                                },
                                "nested_ignored": {
                                    "type": "boolean",
                                    "description": "页面存在嵌套声明时为 true；内层字段不进 fields",
                                },
                                "nested_ignored_keys": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "被忽略的内层 key（文档顺序、去重）",
                                },
                            },
                            "required": [
                                "version",
                                "fields",
                                "nested_ignored",
                                "nested_ignored_keys",
                            ],
                        },
                        "metadata": {"type": "object"},
                    },
                    "required": ["success", "code", "message", "data"],
                }
            }
        },
    }
}

_EDITABLE_PUT_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "description": (
            "保存成功；返回完整创作对象（含 content），version +1。"
            "values 为空对象时不写库、不升版本，原样返回当前对象"
        )
    },
    409: {"description": "版本冲突 artifact_conflict；data.current 为最新完整对象"},
    422: {
        "description": (
            "值级校验失败（validation_error），或页面存在嵌套声明（data.reason=nested_editable）"
        )
    },
}

_EDITABLE_PUT_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "required": ["base_version", "values"],
                    "properties": {
                        "base_version": {
                            "type": "integer",
                            "description": "客户端读到的当前版本",
                        },
                        "values": {
                            "type": "object",
                            "additionalProperties": {"type": "string"},
                            "description": (
                                "已声明的 key → 新值；允许只提交部分 key。"
                                "空对象合法，表示不写入只校验版本"
                            ),
                        },
                        "force": {
                            "type": "boolean",
                            "default": False,
                            "description": "版本不一致时仍覆盖（同 PUT /artifacts）",
                        },
                    },
                }
            }
        },
    }
}


def _require_type(value: Any) -> str:
    kind = str(value or "page").strip().lower()
    if kind not in STORED_TYPES:
        raise BadRequestError("产物类型只支持 page / doc；设计稿请走设计工作室")
    return kind


def _require_stored(artifact_id: str) -> None:
    if artifact_id.startswith(DESIGN_PREFIX):
        raise BadRequestError("设计稿请在设计工作室里操作")


def _require_page(artifact_id: str) -> None:
    """可编辑项 / 缩略图只有交互页面（page）支持；design: 前缀先拦下。"""
    if artifact_id.startswith(DESIGN_PREFIX):
        raise BadRequestError("只有交互页面支持这项操作；设计稿请在设计工作室里改")


async def _load_page(artifact_id: str, container: Container) -> Any:
    _require_page(artifact_id)
    artifact = await container.artifacts.get(artifact_id)
    if artifact.type != "page":
        raise BadRequestError("只有交互页面（page）支持可编辑项与缩略图")
    return artifact


def _optional_text(payload: dict[str, Any], key: str) -> str | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise BadRequestError(f"{key} 必须是字符串")
    return value


def _optional_bool(payload: dict[str, Any], key: str, *, default: bool = False) -> bool:
    value = payload.get(key, default)
    if not isinstance(value, bool):
        raise BadRequestError(f"{key} 必须是布尔值")
    return value


def _optional_int(payload: dict[str, Any], key: str) -> int | None:
    value = payload.get(key)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise BadRequestError(f"{key} 必须是整数")
    return value


def _capabilities(payload: dict[str, Any]) -> dict | None:
    """省略 → None（沿用）；空对象 → {}（清空）；其它必须是对象。"""
    if "capabilities" not in payload:
        return None
    value = payload.get("capabilities")
    if value is None:
        return None
    if not isinstance(value, dict):
        raise BadRequestError("capabilities 必须是 JSON 对象")
    return value


def _encode_offset(offset: int) -> str:
    raw = base64.urlsafe_b64encode(str(max(offset, 0)).encode("ascii")).decode("ascii")
    return raw.rstrip("=")


def _decode_offset(token: str | None, *, param: str = "page_token") -> int:
    if not token:
        return 0
    try:
        padded = token + "=" * (-len(token) % 4)
        value = int(base64.urlsafe_b64decode(padded.encode("ascii")).decode("ascii"))
    except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
        raise BadRequestError(f"{param} 无效") from exc
    if value < 0:
        raise BadRequestError(f"{param} 无效")
    return value


def _design_item(design: dict[str, Any]) -> dict[str, Any] | None:
    design_id = str(design.get("id") or "").strip()
    if not design_id:
        return None
    screens = design.get("screens")
    screen_count = design.get("screen_count")
    if not isinstance(screen_count, int):
        screen_count = len(screens) if isinstance(screens, list) else 0
    description = str(design.get("description") or "").strip()
    return {
        "id": f"{DESIGN_PREFIX}{design_id}",
        "type": "design",
        "title": str(design.get("name") or "").strip() or "未命名设计稿",
        "description": description,
        "icon": "",
        "label": "",
        "contract": None,
        "capabilities": {},
        "pinned": False,
        "summary": description,
        "version": _as_int(design.get("version")),
        "screen_count": screen_count,
        "project_id": design.get("project_id"),
        "updated_at": design.get("updated_at") or "",
        "preview": design.get("preview"),
    }


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


#: (过期时刻, 设计稿列表项, 工作室是否可达)；整进程共享，30 秒内不再请求上游。
_design_snapshot_cache: tuple[float, list[dict[str, Any]], bool] | None = None


def clear_design_snapshot_cache() -> None:
    """清空可达性 / 设计稿列表快照；测试夹具用，避免用例互相污染。"""
    global _design_snapshot_cache
    _design_snapshot_cache = None


def _now() -> float:
    return time.monotonic()


async def _fetch_design_snapshot(
    client: httpx.AsyncClient,
) -> tuple[list[dict[str, Any]], bool]:
    """真正请求一次设计工作室；除超时外都用列表专用的 2 秒上限。"""
    try:
        response = await client.get("/api/designs", timeout=DESIGN_SNAPSHOT_TIMEOUT_SECONDS)
    except httpx.TimeoutException:
        logger.warning("artifacts 列表读取设计稿超时，按不可用处理")
        return [], False
    except httpx.HTTPError:
        logger.warning("artifacts 列表读取设计稿失败，跳过 design 类产物")
        return [], False
    if response.status_code >= 400:
        logger.warning("artifacts 列表读取设计稿返回 %s", response.status_code)
        return [], False
    try:
        payload = response.json()
    except ValueError:
        logger.warning("artifacts 列表读取设计稿返回了非 JSON 响应")
        return [], False
    if not isinstance(payload, dict) or payload.get("ok") is False:
        return [], False
    # 合法 JSON 对象即视为工作室可达；缺 designs 等价于空列表。
    designs = payload.get("designs", [])
    if designs is None:
        designs = []
    if not isinstance(designs, list):
        return [], False
    items: list[dict[str, Any]] = []
    for design in designs:
        if isinstance(design, dict):
            item = _design_item(design)
            if item is not None:
                items.append(item)
    return items, True


async def _design_snapshot(
    client: httpx.AsyncClient,
    *,
    with_items: bool = True,
) -> tuple[list[dict[str, Any]], bool]:
    """读取设计稿列表，并区分「真的没有设计稿」与「工作室不可用」。

    设计工作室失败时仍只跳过 design 类产物，不让整个产物列表 503；返回值第二项
    供信封 metadata.design_available 使用。成功、失败、超时都会缓存 30 秒，
    避免故障时每个列表请求都卡 2 秒；``with_items=False`` 时只取可达性。
    """
    global _design_snapshot_cache
    cached = _design_snapshot_cache
    now = _now()
    if cached is not None and now < cached[0]:
        items, available = cached[1], cached[2]
    else:
        items, available = await _fetch_design_snapshot(client)
        _design_snapshot_cache = (
            now + DESIGN_SNAPSHOT_TTL_SECONDS,
            items,
            available,
        )
    return (list(items) if with_items else []), available


async def _read_limited_body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared:
        try:
            if int(declared) > ASSET_MAX_FILE_BYTES:
                raise ValidationError(
                    f"单个资产不能超过 {ASSET_MAX_FILE_BYTES // (1024 * 1024)} MiB",
                    details={"reason": "file_too_large", "max_bytes": ASSET_MAX_FILE_BYTES},
                )
        except ValueError:
            raise BadRequestError("Content-Length 无效") from None
    buffer = bytearray()
    async for chunk in request.stream():
        buffer.extend(chunk)
        if len(buffer) > ASSET_MAX_FILE_BYTES:
            raise ValidationError(
                f"单个资产不能超过 {ASSET_MAX_FILE_BYTES // (1024 * 1024)} MiB",
                details={"reason": "file_too_large", "max_bytes": ASSET_MAX_FILE_BYTES},
            )
    return bytes(buffer)


@router.get("/types")
async def list_artifact_types() -> dict[str, object]:
    """支持的类型说明；page / doc 可发布，design 是 Luma 的只读投影。"""
    return ok(list(TYPE_DESCRIPTIONS), metadata={"count": len(TYPE_DESCRIPTIONS)})


@router.get("", responses=_ARTIFACT_LIST_RESPONSES)
async def list_artifacts(
    type: str | None = Query(default=None, description="design / page / doc；缺省返回全部"),
    limit: int | None = Query(default=None, ge=1, le=200, description="分页大小；缺省返回全部"),
    page_token: str | None = Query(default=None, description="上一页返回的 next_page_token"),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings_dep),
    client: httpx.AsyncClient = Depends(design_client),
) -> dict[str, object]:
    """产物列表（设计稿投影 + 本地 page / doc）。

    - 列表项：``type=page`` 额外带 ``thumbnail_url``；``doc`` / ``design`` 省略该字段。
    - 信封 ``metadata`` 始终带 ``design_available``：设计工作室可达为 true，
      请求失败 / HTTP >= 400 / 响应不是合法 JSON 为 false；工作室不可达时仍返回本地产物。
    """
    kind = type.strip().lower() if isinstance(type, str) and type.strip() else None
    if kind is not None and kind not in ALL_TYPES:
        raise BadRequestError("产物类型只支持 design / page / doc")

    # 一次 GET /api/designs 同时给出设计稿列表与可达性；doc/page 列表不用设计稿
    # 列表，但也要 design_available，所以复用同一次探测（不再重复请求）。
    wants_designs = kind in (None, "design")
    design_items, design_available = await _design_snapshot(client, with_items=wants_designs)

    items: list[dict[str, Any]] = []
    if wants_designs:
        items.extend(design_items)
    if kind is None or kind in STORED_TYPES:
        rows = await container.artifacts.list(kind)
        items.extend(row.to_dict(include_content=False) for row in rows)

    # 只有交互页面且本机有 Chromium 时才给缩略图地址；doc / design / 无浏览器
    # 一律省略该字段（不是 null），App 按字段缺失显示类型图标。
    has_page = any(item.get("type") == "page" for item in items)
    chromium_available = has_page and find_chromium() is not None
    if chromium_available:
        for item in items:
            if item.get("type") == "page":
                item["thumbnail_url"] = page_thumbnail_url(
                    str(item.get("id") or ""), api_prefix=settings.api_v1_prefix
                )

    # 两侧都是 ISO 时间串：按更新时间倒序，缺失时间的排最后。
    items.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    total = len(items)
    offset = _decode_offset(page_token)
    if limit is None:
        page = items[offset:]
        next_token = None
    else:
        page = items[offset : offset + limit]
        next_offset = offset + limit
        next_token = _encode_offset(next_offset) if next_offset < total else None
    return ok(
        page,
        metadata={
            "count": len(page),
            "total": total,
            "type": kind or "all",
            "next_page_token": next_token,
            "design_available": design_available,
        },
    )


@router.post("")
async def create_artifact(
    payload: dict[str, Any] = Body(...),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    kind = _require_type(payload.get("type"))
    content = payload.get("content")
    if content is None:
        content = ""
    if not isinstance(content, str):
        raise BadRequestError("content 必须是字符串")
    pinned = _optional_bool(payload, "pinned")
    artifact = await container.artifacts.create(
        type=kind,
        title=_optional_text(payload, "title"),
        content=content,
        description=_optional_text(payload, "description"),
        icon=_optional_text(payload, "icon"),
        label=_optional_text(payload, "label"),
        contract=_optional_text(payload, "contract"),
        capabilities=_capabilities(payload),
        pinned=pinned,
        meta=payload.get("metadata") if isinstance(payload.get("metadata"), dict) else None,
    )
    return ok(artifact.to_dict())


@router.get("/{artifact_id}")
async def get_artifact(
    artifact_id: str,
    container: Container = Depends(get_container),
    client: httpx.AsyncClient = Depends(design_client),
) -> dict[str, object]:
    if artifact_id.startswith(DESIGN_PREFIX):
        design_id = artifact_id[len(DESIGN_PREFIX) :]
        design = await load_design(client, design_id)
        item = _design_item(design)
        if item is None:
            raise NotFoundError("设计稿不存在")
        return ok(item)
    artifact = await container.artifacts.get(artifact_id)
    return ok(artifact.to_dict())


@router.get("/{artifact_id}/editable", responses=_EDITABLE_GET_RESPONSES)
async def get_artifact_editable(
    artifact_id: str,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """读取页面里声明的可编辑项；没有声明时 ``fields`` 为空数组（不是错误）。

    每个字段带 ``key`` / ``label`` / ``type`` / ``value``；text 另有 ``max_length``，
    color 另有 ``options``。``version`` 是当前产物版本，PUT 时作 ``base_version``。
    页面存在嵌套声明时只返回最外层字段，并用 ``nested_ignored`` /
    ``nested_ignored_keys`` 明确告诉客户端内层被忽略。
    """
    artifact = await _load_page(artifact_id, container)
    page = scan_page(artifact.content or "")
    return ok(
        {
            "version": artifact.version,
            "fields": page.fields,
            "nested_ignored": page.nested_ignored,
            "nested_ignored_keys": page.nested_ignored_keys,
        }
    )


@router.put(
    "/{artifact_id}/editable",
    responses=_EDITABLE_PUT_RESPONSES,
    openapi_extra=_EDITABLE_PUT_OPENAPI,
)
async def update_artifact_editable(
    artifact_id: str,
    payload: dict[str, Any] = Body(...),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """按 key 改写页面里的声明节点，返回完整创作对象（含 content，version +1）。

    请求体：``{"base_version": 整数, "values": {key: 字符串}, "force": 布尔}``。
    允许只提交部分 key；``values: {}`` 合法，只校验版本、不写库不升版本。
    未知 key / 类型不匹配 400，超长 / 非法颜色 / 非法图片地址 / 嵌套声明 422；
    版本冲突原样返回 409 ``artifact_conflict``（``data.current`` 为当前最新版本）。
    保存复用 ``ArtifactRepository.update``，不复制冲突逻辑。
    """
    base_version = payload.get("base_version")
    if not isinstance(base_version, int) or isinstance(base_version, bool):
        raise BadRequestError("base_version 必填，且必须是整数")
    values = payload.get("values")
    if not isinstance(values, dict):
        raise BadRequestError("values 必填，且必须是 JSON 对象")
    for key, value in values.items():
        if not isinstance(key, str):
            raise BadRequestError("values 的键必须是字符串")
        if not isinstance(value, str):
            raise BadRequestError(f"「{key}」的值必须是字符串")
    force = payload.get("force", False)
    if not isinstance(force, bool):
        raise BadRequestError("force 必须是布尔值")

    artifact = await _load_page(artifact_id, container)
    if not values:
        # 空 values 是合法的「无改动保存」：仍按版本规则校验，但不写库、不升版本。
        if artifact.version != base_version and not force:
            current = artifact.to_dict(include_content=True)
            raise ConflictError(
                "产物已被更新，请把改动合并到当前版本后重试；只有明确要丢弃新版本时才带 force",
                code="artifact_conflict",
                details={
                    "artifact_id": str(artifact.id),
                    "version": artifact.version,
                    "base_version": base_version,
                    "title": artifact.title,
                    "content": artifact.content or "",
                    "description": artifact.description or "",
                    "icon": artifact.icon or "",
                    "label": artifact.label or "",
                    "contract": artifact.contract,
                    "capabilities": artifact.capabilities or {},
                    "pinned": bool(artifact.pinned),
                    "current": current,
                },
            )
        return ok(artifact.to_dict())
    new_html = apply_values(artifact.content or "", values)
    updated = await container.artifacts.update(
        artifact_id,
        content=new_html,
        base_version=base_version,
        force=force,
    )
    return ok(updated.to_dict())


@router.get(
    "/{artifact_id}/thumbnail.png",
    responses={200: {"content": {"image/png": {}}, "description": "页面首屏缩略图 PNG"}},
)
async def get_artifact_thumbnail(
    artifact_id: str,
    refresh: bool = Query(default=False, description="忽略缓存重新截图"),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings_dep),
) -> Response:
    """渲染页面首屏 PNG；列表接口只给 URL，真正截图与缓存都在这里。"""
    artifact = await _load_page(artifact_id, container)
    cache_dir = page_thumbnail_dir(settings.design_preview_dir)
    try:
        png, meta = await render_page_thumbnail_png(
            str(artifact.id),
            artifact.version,
            artifact.content or "",
            refresh=refresh,
            cache_dir=cache_dir,
        )
    except PreviewUnavailable as exc:
        raise ThumbnailUnavailable(str(exc)) from exc
    return Response(
        content=png,
        media_type="image/png",
        headers={
            "Content-Disposition": f'inline; filename="{artifact_id}-v{artifact.version}.png"',
            "Cache-Control": "no-store",
            "X-Thumbnail-Version": str(artifact.version),
            "X-Thumbnail-Size": f"{meta.get('width')}x{meta.get('height')}",
            "X-Thumbnail-Scale": f"{meta.get('scale')}",
            "X-Thumbnail-Cached": "1" if meta.get("cached") else "0",
        },
    )


@router.put("/{artifact_id}")
async def update_artifact(
    artifact_id: str,
    payload: dict[str, Any] = Body(...),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_stored(artifact_id)
    content = payload.get("content")
    if content is not None and not isinstance(content, str):
        raise BadRequestError("content 必须是字符串")
    artifact = await container.artifacts.update(
        artifact_id,
        title=_optional_text(payload, "title"),
        content=content,
        description=_optional_text(payload, "description"),
        icon=_optional_text(payload, "icon"),
        label=_optional_text(payload, "label"),
        contract=_optional_text(payload, "contract"),
        capabilities=_capabilities(payload),
        base_version=_optional_int(payload, "base_version"),
        force=_optional_bool(payload, "force"),
    )
    return ok(artifact.to_dict())


@router.delete("/{artifact_id}")
async def delete_artifact(
    artifact_id: str,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_stored(artifact_id)
    await container.artifacts.delete(artifact_id)
    return ok({"id": artifact_id})


@router.post("/{artifact_id}/pin")
async def pin_artifact(
    artifact_id: str,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_stored(artifact_id)
    artifact = await container.artifacts.set_pinned(artifact_id, True)
    return ok({"id": str(artifact.id), "pinned": True, "version": artifact.version})


@router.post("/{artifact_id}/unpin")
async def unpin_artifact(
    artifact_id: str,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_stored(artifact_id)
    artifact = await container.artifacts.set_pinned(artifact_id, False)
    return ok({"id": str(artifact.id), "pinned": False, "version": artifact.version})


@router.get("/{artifact_id}/versions")
async def list_artifact_versions(
    artifact_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    page_token: str | None = Query(default=None),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_stored(artifact_id)
    offset = _decode_offset(page_token)
    rows, total = await container.artifacts.list_versions(artifact_id, limit=limit, offset=offset)
    next_offset = offset + limit
    return ok(
        [row.to_dict(include_content=False) for row in rows],
        metadata={
            "count": len(rows),
            "total": total,
            "next_page_token": _encode_offset(next_offset) if next_offset < total else None,
        },
    )


@router.get("/{artifact_id}/versions/{version}")
async def get_artifact_version(
    artifact_id: str,
    version: int,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_stored(artifact_id)
    row = await container.artifacts.get_version(artifact_id, version)
    return ok(row.to_dict(include_content=True))


@router.post("/{artifact_id}/assets")
async def upload_artifact_asset(
    artifact_id: str,
    request: Request,
    name: str = Query(..., min_length=1, max_length=200, description="原始文件名"),
    mime: str = Query(default="", max_length=200, description="客户端给的 MIME，可留空"),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """上传一个资产。沿用聊天附件的约定：裸请求体 + 查询参数传文件名。"""
    _require_stored(artifact_id)
    data = await _read_limited_body(request)
    asset = await container.artifacts.add_asset(
        artifact_id, file_name=name, content_type=mime, data=data
    )
    usage = await container.artifacts.asset_usage(artifact_id)
    return ok(asset.to_dict(), metadata={"usage": usage})


@router.get("/{artifact_id}/assets")
async def list_artifact_assets(
    artifact_id: str,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_stored(artifact_id)
    assets = await container.artifacts.list_assets(artifact_id)
    usage = await container.artifacts.asset_usage(artifact_id)
    return ok(
        {"assets": [asset.to_dict() for asset in assets], "usage": usage},
        metadata={"count": len(assets)},
    )


@router.get("/{artifact_id}/assets/{asset_id}")
async def download_artifact_asset(
    artifact_id: str,
    asset_id: str,
    container: Container = Depends(get_container),
) -> Response:
    _require_stored(artifact_id)
    asset, data = await container.artifacts.read_asset(artifact_id, asset_id)
    fallback = asset.file_name.encode("ascii", "ignore").decode("ascii") or "asset"
    quoted = quote(asset.file_name, safe="")
    return Response(
        content=data,
        media_type=asset.content_type,
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{quoted}"
            ),
            "Content-Length": str(len(data)),
            "X-Artifact-Asset-Id": asset.id.hex,
            "X-Artifact-Asset-Sha256": asset.sha256,
        },
    )


@router.delete("/{artifact_id}/assets/{asset_id}")
async def delete_artifact_asset(
    artifact_id: str,
    asset_id: str,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_stored(artifact_id)
    asset = await container.artifacts.delete_asset(artifact_id, asset_id)
    usage = await container.artifacts.asset_usage(artifact_id)
    return ok({"id": asset.id.hex, "deleted": True}, metadata={"usage": usage})


def _sibling_gaps(nodes: list[dict[str, Any]]) -> list[str]:
    """计算同级组件（如卡片列表）的精确垂直/水平间距，供聊天里的 Agent 准确读出数值。"""
    compiled = [c for c in (compile_node(n) for n in nodes) if c is not None]
    if len(compiled) < 2:
        return []
    notes: list[str] = []
    by_y = sorted(compiled, key=lambda n: (n["y"], n["x"]))
    v_gaps: list[tuple[str, str, float]] = []
    for a, b in zip(by_y, by_y[1:], strict=False):
        # 水平投影有重叠才算垂直相邻
        overlap_x = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
        gap = round(b["y"] - (a["y"] + a["h"]), 2)
        if overlap_x > 0 and 0 <= gap <= 240:
            v_gaps.append((a["name"] or a["type"], b["name"] or b["type"], gap))
    if v_gaps:
        parts = [f"{a} -> {b}: {g:g}px" for a, b, g in v_gaps[:8]]
        notes.append("垂直间距(gap_y): " + "，".join(parts))
    by_x = sorted(compiled, key=lambda n: (n["x"], n["y"]))
    h_gaps: list[tuple[str, str, float]] = []
    for a, b in zip(by_x, by_x[1:], strict=False):
        overlap_y = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
        gap = round(b["x"] - (a["x"] + a["w"]), 2)
        if overlap_y > 0 and 0 <= gap <= 240:
            h_gaps.append((a["name"] or a["type"], b["name"] or b["type"], gap))
    if h_gaps:
        parts = [f"{a} -> {b}: {g:g}px" for a, b, g in h_gaps[:8]]
        notes.append("水平间距(gap_x): " + "，".join(parts))
    return notes


def _render_design_node_lines(node: dict[str, Any], depth: int = 0) -> list[str]:
    compiled = compile_node(node)
    if compiled is None:
        return []
    indent = "  " * depth
    parts = [
        f"[{compiled['type']}] {compiled['name'] or compiled['id'] or 'unnamed'}",
        f"pos=({compiled['x']:g},{compiled['y']:g}) size={compiled['w']:g}x{compiled['h']:g}",
    ]
    text_block = compiled.get("text")
    if isinstance(text_block, dict) and text_block.get("value"):
        fs = text_block["fontSize"]
        fw = text_block["fontWeight"]
        parts.append(f'text="{text_block["value"]}" font={fs:g}px/{fw}')
    img_block = compiled.get("image")
    if isinstance(img_block, dict) and img_block.get("src"):
        src = str(img_block["src"])
        src_label = src if not src.startswith("data:") else f"data-uri({len(src)}B)"
        px, py = img_block["posX"], img_block["posY"]
        parts.append(f"image={src_label} fit={img_block['fit']} focus=({px:g},{py:g})")
    lines = [f"{indent}- " + " | ".join(parts)]
    raw_children = node.get("children")
    if isinstance(raw_children, list) and raw_children:
        for gap_note in _sibling_gaps(raw_children):
            lines.append(f"{indent}  - {gap_note}")
        for child in raw_children:
            if isinstance(child, dict):
                lines.extend(_render_design_node_lines(child, depth + 1))
    return lines


def _format_design_for_chat(
    doc: dict[str, Any], *, artifact_id: str, screen_id: str | None = None
) -> tuple[str, int]:
    name = str(doc.get("name") or artifact_id).strip()
    version = int(doc.get("version") or 1)
    screens = doc.get("screens") if isinstance(doc.get("screens"), list) else []
    selected = screens
    if screen_id:
        matched = [
            s for s in screens if isinstance(s, dict) and str(s.get("id") or "") == screen_id
        ]
        if matched:
            selected = matched
    lines = [
        f"# 设计稿作品：{name}",
        "",
        f"- 作品 ID：`{artifact_id}`",
        "- 类型：`design`（设计稿 / 画布）",
        f"- 固定版本：`v{version}`",
        f"- 画板总数：{len(screens)}",
        "",
    ]
    for idx, screen in enumerate(selected, start=1):
        if not isinstance(screen, dict):
            continue
        sid = str(screen.get("id") or f"screen-{idx}")
        sname = str(screen.get("name") or f"画板 {idx}")
        sw = screen.get("w") or 390
        sh = screen.get("h") or 844
        bg = screen.get("bg") or doc.get("bg") or "#FFFFFF"
        lines.append(f"## 画板 #{idx}：{sname} (`{sid}`)")
        lines.append(f"- 尺寸：{sw} x {sh}，背景：`{bg}`")
        nodes = screen.get("nodes") if isinstance(screen.get("nodes"), list) else []
        for gap_note in _sibling_gaps(nodes):
            lines.append(f"- {gap_note}")
        lines.append("### 图层结构")
        for node in nodes:
            if isinstance(node, dict):
                lines.extend(_render_design_node_lines(node, 0))
        lines.append("")
    return "\n".join(lines).strip() + "\n", version


@router.post("/{artifact_id}/chat-upload")
async def upload_artifact_for_chat(
    artifact_id: str,
    payload: dict[str, Any] = Body(default_factory=dict),
    settings: Settings = Depends(get_settings_dep),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """把创作作品（文档 / 设计稿 / 页面）按固定版本整理为聊天附件，供 Agent 准确读取。"""
    screen_id = str(payload.get("screen_id") or "").strip() or None
    if artifact_id.startswith(DESIGN_PREFIX):
        design_id = artifact_id.removeprefix(DESIGN_PREFIX)
        doc = await load_design(settings, design_id)
        title = str(doc.get("name") or design_id).strip()
        markdown, version = _format_design_for_chat(
            doc, artifact_id=artifact_id, screen_id=screen_id
        )
        redacted = redact_text(container, markdown).encode("utf-8")

        async def _design_chunks() -> AsyncIterator[bytes]:
            yield redacted

        uploaded = await save_upload(
            settings,
            name=f"{title}-v{version}.md",
            mime="text/markdown",
            chunks=_design_chunks(),
        )
        return ok(
            {
                "id": uploaded.id,
                "name": uploaded.name,
                "size": uploaded.size,
                "mime": uploaded.mime,
                "artifact_id": artifact_id,
                "artifact_type": "design",
                "version": version,
                "screen_id": screen_id,
            }
        )

    artifact = await container.artifacts.get(artifact_id)
    title = (artifact.title or artifact.type).strip()
    version = int(artifact.version or 1)
    raw_content = artifact.content or ""
    if artifact.type == "page":
        header = (
            f"<!-- Flux Artifact: id={artifact.id} type=page title={title} version=v{version} -->\n"
        )
        body = redact_text(container, header + raw_content).encode("utf-8")
        ext, mime = "html", "text/html"
    else:
        headings = re.findall(r"^(#{1,3}\s+.+)$", raw_content, flags=re.MULTILINE)
        toc = (
            ("\n".join(f"- {h.lstrip('#').strip()}" for h in headings[:20]) + "\n\n")
            if headings
            else ""
        )
        doc_text = (
            f"# 文档作品：{title}\n\n"
            f"- 作品 ID：`{artifact.id}`\n"
            f"- 固定版本：`v{version}`\n\n"
            + (f"## 章节目录\n{toc}" if toc else "")
            + f"## 正文\n\n{raw_content}\n"
        )
        body = redact_text(container, doc_text).encode("utf-8")
        ext, mime = "md", "text/markdown"

    async def _artifact_chunks() -> AsyncIterator[bytes]:
        yield body

    uploaded = await save_upload(
        settings,
        name=f"{title}-v{version}.{ext}",
        mime=mime,
        chunks=_artifact_chunks(),
    )
    return ok(
        {
            "id": uploaded.id,
            "name": uploaded.name,
            "size": uploaded.size,
            "mime": uploaded.mime,
            "artifact_id": artifact.id,
            "artifact_type": artifact.type,
            "version": version,
            "screen_id": None,
        }
    )
