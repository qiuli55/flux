"""R1 Flux-side API for read-only Bot task follow links."""

from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.core.bot_links import DEFAULT_INVITE_SECONDS, DEFAULT_LINK_SECONDS, FluxBotLinkService
from flux.errors import BadRequestError, NotFoundError, PermissionDeniedError
from flux.models.bot_link import SNAPSHOT_FIELDS

router = APIRouter(prefix="/bot-links", tags=["bot-links"])


class BotLinkCreateRequest(BaseModel):
    task_id: str
    target_node_id: str = Field(min_length=1, max_length=128)
    target_chat_id: str = Field(min_length=1, max_length=128)
    target_user_id: str = Field(min_length=1, max_length=128)
    fields: list[str] = Field(min_length=1, max_length=len(SNAPSHOT_FIELDS))
    title: str | None = Field(default=None, max_length=240)
    summary: str | None = Field(default=None, max_length=1000)
    client_request_id: str = Field(min_length=1, max_length=64)
    expires_in_seconds: int = Field(default=DEFAULT_LINK_SECONDS, ge=60, le=DEFAULT_LINK_SECONDS)


class BotLinkClaimRequest(BaseModel):
    link_ref: str = Field(min_length=1, max_length=64)
    invite_token: str = Field(min_length=16, max_length=256)
    claim_request_id: str = Field(min_length=1, max_length=64)
    bot_user_id: str = Field(min_length=1, max_length=128)


def _owner(request: Request, container: Container) -> str:
    principal = getattr(request.state, "principal", None) or {}
    user = str(
        principal.get("cloud_user_id") or getattr(request.state, "cloud_user_id", None) or ""
    ).strip()
    if user:
        return user
    configured = str(container.settings.assistant_cloud_owner_id or "").strip()
    if configured:
        return configured
    if request.client and request.client.host in {"127.0.0.1", "::1", "localhost"}:
        return "local"
    raise PermissionDeniedError("无法确定当前 Flux 用户", code="cloud_login_required")


def _task_id(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise BadRequestError("task_id 不是合法 UUID", code="validation_error") from exc


def _service(container: Container) -> FluxBotLinkService:
    service = getattr(container, "bot_links", None)
    if service is None:
        service = FluxBotLinkService(container.session_factory)
        container.bot_links = service
    return service


def _require_enabled(container: Container) -> None:
    if not getattr(container.settings, "flux_bot_follow_enabled", False):
        raise NotFoundError("Flux Bot 跟进能力未启用", code="feature_disabled")


@router.post("")
async def create_link(
    payload: BotLinkCreateRequest,
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_enabled(container)
    owner = _owner(request, container)
    task = await container.task_repo.get(_task_id(payload.task_id))
    if task.origin == "assistant":
        raise NotFoundError("任务不存在", code="not_found")
    service = _service(container)
    link, created = await service.create_or_replay(
        owner_id=owner,
        task=task,
        target_node_id=payload.target_node_id,
        target_chat_id=payload.target_chat_id,
        target_user_id=payload.target_user_id,
        fields=payload.fields,
        title=payload.title,
        summary=payload.summary,
        client_request_id=payload.client_request_id,
        expires_in_seconds=payload.expires_in_seconds,
    )
    # 邀请令牌只在创建响应中出现一次。数据库仅保存其摘要。
    invite_token = getattr(link, "_invite_token", None) if created else None
    return ok(
        {"link": link.to_dict(), "invite_token": invite_token},
        metadata={"created": created, "expires_in_seconds": DEFAULT_INVITE_SECONDS},
    )


@router.post("/claim")
async def claim_link(
    payload: BotLinkClaimRequest,
    request: Request,
    container: Container = Depends(get_container),
    x_flux_bot_service_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_enabled(container)
    expected = str(getattr(container.settings, "flux_bot_link_service_token", "") or "").strip()
    if (
        not expected
        or not x_flux_bot_service_token
        or not hmac.compare_digest(x_flux_bot_service_token, expected)
    ):
        raise PermissionDeniedError("需要受信任的 Bot 服务身份", code="permission_denied")
    link = await _service(container).claim(
        link_ref=payload.link_ref,
        invite_token=payload.invite_token,
        claim_request_id=payload.claim_request_id,
        bot_user_id=payload.bot_user_id,
    )
    return ok({"link": link.to_dict()})


@router.get("/{link_ref}")
async def get_link_snapshot(
    link_ref: str,
    request: Request,
    after_revision: int = 0,
    container: Container = Depends(get_container),
    x_flux_bot_service_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_enabled(container)
    expected = str(getattr(container.settings, "flux_bot_link_service_token", "") or "").strip()
    if (
        not expected
        or not x_flux_bot_service_token
        or not hmac.compare_digest(x_flux_bot_service_token, expected)
    ):
        raise PermissionDeniedError("需要受信任的 Bot 服务身份", code="permission_denied")
    link, changed = await _service(container).snapshot(
        link_ref=link_ref, after_revision=after_revision
    )
    if not changed:
        return {
            "success": True,
            "code": "ok",
            "message": "",
            "data": None,
            "metadata": {"revision": link.revision},
        }
    return ok({"link": link.to_dict()}, metadata={"revision": link.revision})


@router.post("/{link_ref}/resolve")
async def resolve_link(
    link_ref: str,
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_enabled(container)
    owner = _owner(request, container)
    link = await _service(container).resolve(link_ref=link_ref, owner_id=owner)
    return ok(
        {
            "link_ref": link.link_ref,
            "open_ref": link.open_ref,
            "open_url": f"flux://work/open?ref={link.open_ref}",
            "task_id": str(link.task_id),
            "target_version": link.source_revision,
        }
    )


@router.delete("/{link_ref}")
async def revoke_link(
    link_ref: str,
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_enabled(container)
    owner = _owner(request, container)
    link = await _service(container).revoke(link_ref=link_ref, owner_id=owner)
    return ok({"link": link.to_dict()})
