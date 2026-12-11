"""Account send preferences and durable follow-up submissions."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from flux.api.auth import chat_account_key, chat_preference_identity
from flux.api.deps import get_container
from flux.api.response import ok
from flux.cloud.chat_preferences import device_preference_route, request_cloud_preference
from flux.container import Container
from flux.core.attachment_store import resolve_uploads
from flux.errors import ValidationError

router = APIRouter(tags=["chat-turns"])


class PreferenceUpdate(BaseModel):
    send_while_running: Literal["queue", "interrupt"]
    revision: int = Field(ge=0)


class TurnSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: uuid.UUID
    preferences_revision: int = Field(ge=0)
    observed_run_id: str | None = Field(default=None, max_length=64)
    content: str = Field(default="", max_length=8000)
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)
    attachment_delivery: Literal["reference", "direct"] = "reference"


def _preference_identity(
    request: Request, container: Container
) -> tuple[str, tuple[str, str] | None]:
    settings = container.settings
    account, token = chat_preference_identity(request, settings)
    if token:
        return account, ("/api/me/chat-preferences", token)
    if device := device_preference_route(settings):
        path, token, device_id = device
        owner = settings.assistant_cloud_owner_id.strip()
        return (chat_account_key(owner) if owner else f"device:{device_id}"), (path, token)
    return account, None


@router.get("/me/chat-preferences")
async def read_preferences(request: Request, container: Container = Depends(get_container)):
    account, cloud = _preference_identity(request, container)
    if cloud:
        return ok(await request_cloud_preference(container.settings, cloud))
    return ok(await container.chat_turns.repo.preference(account))


@router.patch("/me/chat-preferences")
async def change_preferences(
    body: PreferenceUpdate, request: Request, container: Container = Depends(get_container)
):
    account, cloud = _preference_identity(request, container)
    if cloud:
        return ok(
            await request_cloud_preference(container.settings, cloud, update=body.model_dump())
        )
    return ok(
        await container.chat_turns.repo.set_preference(
            account, body.send_while_running, body.revision
        )
    )


@router.post("/tasks/{task_id}/turns")
async def accept_turn(
    task_id: uuid.UUID,
    body: TurnSubmission,
    request: Request,
    container: Container = Depends(get_container),
):
    account, cloud = _preference_identity(request, container)
    content = body.content.strip()
    if not content and not body.attachment_ids:
        raise ValidationError("消息内容不能为空")
    original = await container.chat_turns.repo.list(task_id, request_id=body.request_id)
    if not original:
        files = resolve_uploads(container.settings, body.attachment_ids)
        if files and body.attachment_delivery == "direct":
            task = await container.task_repo.get(task_id)
            await container.task_run_service.validate_direct_attachments(task, files)
    preference = (
        await request_cloud_preference(container.settings, cloud)
        if cloud and not original
        else None
    )
    receipt = await container.chat_turns.repo.accept(
        task_id,
        account,
        request_id=body.request_id,
        revision=body.preferences_revision,
        observed_run_id=body.observed_run_id,
        content=content,
        attachment_ids=body.attachment_ids,
        attachment_delivery=body.attachment_delivery,
        cloud_preference=preference,
    )
    await container.chat_turns.notify(task_id)
    return ok(receipt)


@router.get("/tasks/{task_id}/turns")
async def read_turns(
    task_id: uuid.UUID,
    request: Request,
    request_id: uuid.UUID | None = None,
    container: Container = Depends(get_container),
):
    _preference_identity(request, container)
    task = await container.task_repo.get(task_id)
    turns = await container.chat_turns.repo.list(task_id, request_id=request_id)
    paused = task.status in {"failed", "cancelled"} and bool(turns)
    if paused and task.status == "cancelled" and task.run_id:
        run = await container.run_repo.get(task.run_id)
        paused = run is None or run.finish_reason != "followup_interrupt"
    return ok(
        {
            "run_id": task.run_id,
            "task_status": task.status,
            "paused": paused,
            "paused_reason": (
                "manual_stop" if task.status == "cancelled" else "previous_run_failed"
            )
            if paused
            else None,
            "revision": await container.chat_turns.repo.revision(task_id),
            "turns": turns,
        }
    )


@router.post("/tasks/{task_id}/turns/{turn_id}/withdraw")
async def withdraw_turn(
    task_id: uuid.UUID,
    turn_id: uuid.UUID,
    request: Request,
    container: Container = Depends(get_container),
):
    account, _ = _preference_identity(request, container)
    receipt = await container.chat_turns.repo.withdraw(task_id, turn_id, account)
    await container.chat_turns.notify(task_id)
    return ok(receipt)


class TurnResume(BaseModel):
    retry_turn_id: uuid.UUID | None = None


@router.post("/tasks/{task_id}/turns/resume")
async def resume_turns(
    task_id: uuid.UUID,
    request: Request,
    body: TurnResume | None = None,
    container: Container = Depends(get_container),
):
    _preference_identity(request, container)
    await container.chat_turns.advance(
        task_id,
        resume=True,
        retry_turn_id=body.retry_turn_id if body else None,
    )
    return await read_turns(task_id, request, container=container)
