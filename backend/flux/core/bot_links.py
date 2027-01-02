"""Flux-side authorization and minimal snapshot service for Bot follow links."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.core.agent_runtime.run_repository import as_utc, utcnow
from flux.enums import TaskStatus
from flux.errors import BadRequestError, ConflictError, NotFoundError
from flux.logging import get_logger
from flux.models.bot_link import (
    LINK_ACTIVE,
    LINK_EXPIRED,
    LINK_REVOKED,
    SNAPSHOT_FIELDS,
    FluxBotLink,
)
from flux.models.task import Task

logger = get_logger(__name__)

DEFAULT_INVITE_SECONDS = 300
DEFAULT_LINK_SECONDS = 7 * 24 * 60 * 60


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _ref(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(24)}"


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if value else None


def _text(value: object, limit: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    return cleaned[:limit] if cleaned else None


def build_snapshot(
    task: Task, *, fields: list[str], title: str | None, summary: str | None
) -> dict[str, Any]:
    """Build the smallest useful projection. Unknown fields are never copied."""
    allowed = [name for name in fields if name in SNAPSHOT_FIELDS]
    snapshot: dict[str, Any] = {"work_state": "running", "sync_state": "fresh"}
    status = str(task.status)
    if status == TaskStatus.PENDING.value:
        snapshot["work_state"] = "queued"
    elif status == TaskStatus.RUNNING.value:
        snapshot["work_state"] = "running"
    elif status == TaskStatus.WAITING_FOR_USER_DECISION.value:
        snapshot["work_state"] = "waiting_user"
    elif status == TaskStatus.COMPLETED.value:
        snapshot["work_state"] = "completed"
    elif status == TaskStatus.CANCELLED.value:
        snapshot["work_state"] = "cancelled"
    else:
        snapshot["work_state"] = "failed"
    if "status" in allowed:
        snapshot["status"] = status
    if "progress" in allowed:
        snapshot["progress"] = None
    if "attention" in allowed:
        pending = task.pending_decision()
        snapshot["attention"] = (
            [
                {
                    "decision_ref": hashlib.sha256(
                        str(pending.get("id") or "").encode()
                    ).hexdigest()[:24],
                    "kind": "decision",
                    "summary": _text(pending.get("question"), 240) or "需要你确认",
                }
            ]
            if isinstance(pending, dict)
            else []
        )
    if "result_summary" in allowed:
        raw = task.result if isinstance(task.result, dict) else {}
        snapshot["result_summary"] = _text(raw.get("summary") or raw.get("reply"), 1000)
    if "verification" in allowed:
        raw = task.result if isinstance(task.result, dict) else {}
        checks = raw.get("checks") if isinstance(raw.get("checks"), list) else []
        passed = sum(
            1
            for item in checks
            if isinstance(item, dict)
            and str(item.get("outcome") or "").lower() in {"passed", "checked", "completed", "ok"}
        )
        snapshot["verification"] = {"passed": passed, "total": len(checks)}
    if "updated_at" in allowed:
        snapshot["updated_at"] = _iso(as_utc(task.updated_at))
    if title is not None:
        snapshot["title"] = title[:240]
    if summary is not None:
        snapshot["summary"] = summary[:1000]
    return snapshot


class FluxBotLinkService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create_or_replay(
        self,
        *,
        owner_id: str,
        task: Task,
        target_node_id: str,
        target_chat_id: str,
        target_user_id: str,
        fields: list[str],
        title: str | None,
        summary: str | None,
        client_request_id: str,
        expires_in_seconds: int = DEFAULT_LINK_SECONDS,
        invite_seconds: int = DEFAULT_INVITE_SECONDS,
    ) -> tuple[FluxBotLink, bool]:
        unknown = [name for name in fields if name not in SNAPSHOT_FIELDS]
        if unknown:
            raise BadRequestError(
                "包含不支持的字段", code="unsupported_field", details={"fields": unknown}
            )
        if expires_in_seconds < 60 or expires_in_seconds > DEFAULT_LINK_SECONDS:
            raise BadRequestError(
                "有效期必须在 60 秒到 7 天之间",
                code="invalid_expiry",
                details={"expires_in_seconds": expires_in_seconds},
            )
        now = utcnow()
        token = secrets.token_urlsafe(32)
        async with self._session_factory() as session:
            existing = await session.scalar(
                select(FluxBotLink).where(
                    FluxBotLink.owner_id == owner_id,
                    FluxBotLink.task_id == task.id,
                    FluxBotLink.target_node_id == target_node_id,
                )
            )
            if existing is not None:
                if existing.state != LINK_ACTIVE:
                    raise ConflictError(
                        "该任务已有失效的关联，请使用新的请求重新授权", code="link_unavailable"
                    )
                if (
                    existing.target_chat_id != target_chat_id
                    or existing.target_user_id != target_user_id
                    or sorted(existing.fields or []) != sorted(fields)
                    or existing.title != (title or None)
                    or existing.summary != (summary or None)
                ):
                    raise ConflictError(
                        "已有授权的字段或目标不同，请先撤销再重新授权", code="link_conflict"
                    )
                return existing, False
            link = FluxBotLink(
                id=uuid.uuid4(),
                owner_id=owner_id,
                task_id=task.id,
                project_id=task.project_id,
                link_ref=_ref("lnk"),
                open_ref=_ref("open"),
                target_node_id=target_node_id,
                target_chat_id=target_chat_id,
                target_user_id=target_user_id,
                fields=fields,
                title=(title or None),
                summary=(summary or None),
                state=LINK_ACTIVE,
                revision=1,
                source_revision=1,
                snapshot=build_snapshot(task, fields=fields, title=title, summary=summary),
                invite_token_hash=_hash_token(token),
                invite_expires_at=now
                + timedelta(seconds=max(60, min(invite_seconds, DEFAULT_INVITE_SECONDS))),
                claim_request_id=client_request_id,
                expires_at=now + timedelta(seconds=expires_in_seconds),
                created_at=now,
                updated_at=now,
            )
            link._invite_token = f"{link.link_ref}.{token}"
            session.add(link)
            await session.commit()
            await session.refresh(link)
        return link, True

    async def claim(
        self, *, link_ref: str, invite_token: str, claim_request_id: str, bot_user_id: str
    ) -> FluxBotLink:
        async with self._session_factory() as session:
            link = await session.scalar(select(FluxBotLink).where(FluxBotLink.link_ref == link_ref))
            if link is None or link.state != LINK_ACTIVE:
                raise NotFoundError("关联不存在或已失效", code="link_unavailable")
            if link.target_user_id != bot_user_id:
                raise NotFoundError("关联不存在或已失效", code="link_unavailable")
            if link.claimed_at is not None:
                if link.claim_request_id == claim_request_id:
                    return link
                raise ConflictError("邀请已被使用", code="invite_consumed")
            if link.invite_expires_at is None or as_utc(link.invite_expires_at) <= utcnow():
                link.state = LINK_EXPIRED
                link.invite_token_hash = None
                await session.commit()
                raise ConflictError("邀请已过期，请重新授权", code="invite_expired")
            supplied_secret = invite_token.partition(".")[2]
            if not hmac.compare_digest(link.invite_token_hash or "", _hash_token(supplied_secret)):
                raise NotFoundError("关联不存在或已失效", code="link_unavailable")
            link.claimed_at = utcnow()
            link.claim_request_id = claim_request_id
            link.invite_token_hash = None
            link.invite_expires_at = None
            link.revision += 1
            await session.commit()
            await session.refresh(link)
            return link

    async def snapshot(self, *, link_ref: str, after_revision: int = 0) -> tuple[FluxBotLink, bool]:
        async with self._session_factory() as session:
            link = await session.scalar(select(FluxBotLink).where(FluxBotLink.link_ref == link_ref))
            if link is None:
                raise NotFoundError("关联不存在或已失效", code="link_unavailable")
            if link.state == LINK_REVOKED:
                raise NotFoundError("关联已撤销", code="link_revoked")
            if link.expires_at is not None and as_utc(link.expires_at) <= utcnow():
                if link.state == LINK_ACTIVE:
                    link.state = LINK_EXPIRED
                    link.snapshot = None
                    await session.commit()
                raise NotFoundError("关联已过期", code="link_expired")
            if link.state != LINK_ACTIVE:
                raise NotFoundError("关联不存在或已失效", code="link_unavailable")
            task = await session.get(Task, link.task_id)
            if task is None:
                raise NotFoundError("原任务已不存在", code="link_unavailable")
            fresh = build_snapshot(
                task, fields=list(link.fields or []), title=link.title, summary=link.summary
            )
            if fresh != (link.snapshot or {}):
                link.snapshot = fresh
                link.revision += 1
                link.source_revision += 1
                await session.commit()
                await session.refresh(link)
                return link, True
            return link, link.revision > after_revision

    async def resolve(self, *, ref: str, owner_id: str) -> FluxBotLink:
        async with self._session_factory() as session:
            link = await session.scalar(
                select(FluxBotLink).where(
                    or_(FluxBotLink.link_ref == ref, FluxBotLink.open_ref == ref)
                )
            )
            if link is None or link.owner_id != owner_id or link.state != LINK_ACTIVE:
                raise NotFoundError("关联不存在或已失效", code="link_unavailable")
            if link.expires_at is not None and as_utc(link.expires_at) <= utcnow():
                raise NotFoundError("关联已过期", code="link_expired")
            return link

    async def claimed_targets(self, *, owner_id: str) -> list[FluxBotLink]:
        now = utcnow()
        statement = (
            select(FluxBotLink)
            .where(
                FluxBotLink.owner_id == owner_id,
                FluxBotLink.state == LINK_ACTIVE,
                FluxBotLink.claimed_at.is_not(None),
                or_(FluxBotLink.expires_at.is_(None), FluxBotLink.expires_at > now),
            )
            .order_by(FluxBotLink.updated_at.desc())
        )
        async with self._session_factory() as session:
            links = list(await session.scalars(statement))
        targets: dict[tuple[str, str, str], FluxBotLink] = {}
        for link in links:
            key = (link.target_node_id, link.target_chat_id, link.target_user_id)
            targets.setdefault(key, link)
        return list(targets.values())

    async def revoke(
        self, *, link_ref: str, owner_id: str, reason: str = "owner_revoked"
    ) -> FluxBotLink:
        async with self._session_factory() as session:
            result = await session.execute(
                update(FluxBotLink)
                .where(
                    FluxBotLink.link_ref == link_ref,
                    FluxBotLink.owner_id == owner_id,
                    FluxBotLink.state != LINK_REVOKED,
                )
                .values(
                    state=LINK_REVOKED,
                    revoked_at=utcnow(),
                    revoked_reason=reason[:128],
                    snapshot=None,
                    invite_token_hash=None,
                    invite_expires_at=None,
                    updated_at=utcnow(),
                )
            )
            if result.rowcount != 1:
                existing = await session.scalar(
                    select(FluxBotLink).where(FluxBotLink.link_ref == link_ref)
                )
                if existing is None or existing.owner_id != owner_id:
                    raise NotFoundError("关联不存在或已失效", code="link_unavailable")
                if existing.state == LINK_REVOKED:
                    await session.commit()
                    return existing
                raise ConflictError("关联状态已变化，请刷新", code="link_conflict")
            link = await session.scalar(select(FluxBotLink).where(FluxBotLink.link_ref == link_ref))
            if link is None:
                raise NotFoundError("关联不存在或已失效", code="link_unavailable")
            await session.commit()
            return link

    async def list_for_owner(
        self, *, owner_id: str, task_id: uuid.UUID | None = None
    ) -> list[FluxBotLink]:
        statement = select(FluxBotLink).where(FluxBotLink.owner_id == owner_id)
        if task_id is not None:
            statement = statement.where(FluxBotLink.task_id == task_id)
        statement = statement.order_by(FluxBotLink.updated_at.desc()).limit(100)
        async with self._session_factory() as session:
            return list(await session.scalars(statement))


__all__ = [
    "DEFAULT_INVITE_SECONDS",
    "DEFAULT_LINK_SECONDS",
    "FluxBotLinkService",
    "build_snapshot",
]
