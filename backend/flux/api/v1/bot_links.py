"""R1 Flux-side API for read-only Bot task follow links."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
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
    target_node_id: str | None = Field(default=None, min_length=1, max_length=128)
    target_chat_id: str | None = Field(default=None, min_length=1, max_length=128)
    target_user_id: str | None = Field(default=None, min_length=1, max_length=128)
    # 编码后的三元组（每项最长 128）base64 后可超过 512，故放宽到 1024。
    target_id: str | None = Field(default=None, min_length=1, max_length=1024)
    fields: list[str] = Field(min_length=1, max_length=len(SNAPSHOT_FIELDS))
    title: str | None = Field(default=None, max_length=240)
    summary: str | None = Field(default=None, max_length=1000)
    client_request_id: str = Field(min_length=1, max_length=64)
    expires_in_seconds: int | None = Field(default=None, ge=60, le=DEFAULT_LINK_SECONDS)
    expires_in: int | None = Field(default=None, ge=60, le=DEFAULT_LINK_SECONDS)


class BotLinkClaimRequest(BaseModel):
    link_ref: str = Field(min_length=1, max_length=64)
    invite_token: str = Field(min_length=16, max_length=256)
    claim_request_id: str = Field(min_length=1, max_length=64)
    bot_user_id: str = Field(min_length=1, max_length=128)


class BotLinkResolveRequest(BaseModel):
    ref: str = Field(min_length=1, max_length=64)


CLIENT_FIELDS = frozenset({"status", "checks", "locator"})


def _target_id(node_id: str, chat_id: str, user_id: str) -> str:
    raw = json.dumps(
        {"target_node_id": node_id, "target_chat_id": chat_id, "target_user_id": user_id},
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _resolve_target(payload: BotLinkCreateRequest, owner: str) -> tuple[str, str, str]:
    if all((payload.target_node_id, payload.target_chat_id, payload.target_user_id)):
        return (payload.target_node_id, payload.target_chat_id, payload.target_user_id)
    target_id = str(payload.target_id)
    try:
        padding = "=" * (-len(target_id) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(target_id + padding))
        target = tuple(
            decoded[key] for key in ("target_node_id", "target_chat_id", "target_user_id")
        )
        if not all(isinstance(value, str) and 1 <= len(value) <= 128 for value in target):
            raise ValueError
        return target
    except (
        ValueError,
        KeyError,
        TypeError,
        UnicodeDecodeError,
        binascii.Error,
        json.JSONDecodeError,
    ):
        if len(target_id) > 128:
            raise BadRequestError("target_id 长度不能超过 128", code="validation_error") from None
        return (target_id, target_id, owner)


def _canonical_fields(fields: list[str]) -> list[str]:
    unknown = [name for name in fields if name not in SNAPSHOT_FIELDS | CLIENT_FIELDS]
    if unknown:
        raise BadRequestError(
            "包含不支持的字段", code="unsupported_field", details={"fields": unknown}
        )
    return list(
        dict.fromkeys(
            "verification" if name == "checks" else name for name in fields if name != "locator"
        )
    )


def _client_fields(fields: list[str]) -> list[str]:
    result = list(fields)
    if "verification" in fields:
        result.append("checks")
    result.append("locator")
    return result


def _bot_target(link: object) -> dict[str, object]:
    return {
        "id": _target_id(link.target_node_id, link.target_chat_id, link.target_user_id),
        "alias": link.target_node_id,
        "verified": link.claimed_at is not None,
    }


def _create_data(link: object, invite_token: str | None) -> dict[str, object]:
    serialized = link.to_dict()
    return {
        "link_ref": link.link_ref,
        "bot_target": _bot_target(link),
        "fields": _client_fields(list(link.fields or [])),
        "expires_at": serialized["expires_at"],
        "invite": invite_token,
        "link": serialized,
        "invite_token": invite_token,
    }


def _resolve_data(link: object) -> dict[str, object]:
    snapshot = dict(link.snapshot or {})
    verification = snapshot.get("verification")
    if not isinstance(verification, dict):
        verification = {}
    return {
        "task_id": str(link.task_id),
        "title": str(link.title or snapshot.get("title") or "Flux 任务"),
        "status": str(snapshot.get("status") or snapshot.get("work_state") or link.state),
        "source_revision": int(link.source_revision or 1),
        "checks": {
            "passed": int(verification.get("passed") or 0),
            "total": int(verification.get("total") or 0),
        },
        "summary": link.summary or snapshot.get("summary") or snapshot.get("result_summary"),
        "link_ref": link.link_ref,
        "open_ref": link.open_ref,
        "open_url": f"flux://work/open?ref={link.open_ref}",
        "target_version": link.source_revision,
    }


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
    targets = (payload.target_node_id, payload.target_chat_id, payload.target_user_id)
    if any(value is not None for value in targets) and not all(targets):
        raise BadRequestError(
            "target_node_id、target_chat_id、target_user_id 必须同时提供",
            code="validation_error",
        )
    if not all(targets) and payload.target_id is None:
        raise BadRequestError("必须提供 target_id 或完整目标三元组", code="validation_error")
    if (
        payload.expires_in is not None
        and payload.expires_in_seconds is not None
        and payload.expires_in != payload.expires_in_seconds
    ):
        raise BadRequestError("expires_in 与 expires_in_seconds 必须一致", code="validation_error")
    _require_enabled(container)
    owner = _owner(request, container)
    task = await container.task_repo.get(_task_id(payload.task_id))
    if task.origin == "assistant":
        raise NotFoundError("任务不存在", code="not_found")
    service = _service(container)
    target_node_id, target_chat_id, target_user_id = _resolve_target(payload, owner)
    expires_in_seconds = payload.expires_in_seconds or payload.expires_in or DEFAULT_LINK_SECONDS
    link, created = await service.create_or_replay(
        owner_id=owner,
        task=task,
        target_node_id=target_node_id,
        target_chat_id=target_chat_id,
        target_user_id=target_user_id,
        fields=_canonical_fields(payload.fields),
        title=payload.title,
        summary=payload.summary,
        client_request_id=payload.client_request_id,
        expires_in_seconds=expires_in_seconds,
    )
    # 邀请令牌只在创建响应中出现一次。数据库仅保存其摘要。
    invite_token = getattr(link, "_invite_token", None) if created else None
    return ok(
        _create_data(link, invite_token),
        metadata={"created": created, "expires_in_seconds": DEFAULT_INVITE_SECONDS},
    )


@router.get("/targets")
async def list_targets(
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_enabled(container)
    owner = _owner(request, container)
    links = await _service(container).claimed_targets(owner_id=owner)
    return ok(
        [
            {
                "id": _target_id(link.target_node_id, link.target_chat_id, link.target_user_id),
                "alias": link.target_node_id,
                "verified": True,
            }
            for link in links
        ]
    )


@router.post("/resolve")
async def resolve_link_reference(
    payload: BotLinkResolveRequest,
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_enabled(container)
    owner = _owner(request, container)
    link = await _service(container).resolve(ref=payload.ref, owner_id=owner)
    return ok(_resolve_data(link))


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
    link = await _service(container).resolve(ref=link_ref, owner_id=owner)
    return ok(_resolve_data(link))


@router.delete("/{link_ref}")
async def revoke_link(
    link_ref: str,
    request: Request,
    container: Container = Depends(get_container),
) -> dict[str, object]:
    _require_enabled(container)
    owner = _owner(request, container)
    link = await _service(container).revoke(link_ref=link_ref, owner_id=owner)
    return ok({"revoked": True, "link": link.to_dict()})
