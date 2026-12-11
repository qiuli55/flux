"""Account send preferences and durable follow-up submissions."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from flux.api.auth import chat_preference_account
from flux.api.deps import get_container
from flux.api.response import ok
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


@router.get("/me/chat-preferences")
async def read_preferences(request: Request, container: Container = Depends(get_container)):
    account = chat_preference_account(request, container.settings)
    return ok(await container.chat_turns.repo.preference(account))


@router.patch("/me/chat-preferences")
async def change_preferences(
    body: PreferenceUpdate, request: Request, container: Container = Depends(get_container)
):
    account = chat_preference_account(request, container.settings)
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
    account = chat_preference_account(request, container.settings)
    content = body.content.strip()
    if not content and not body.attachment_ids:
        raise ValidationError("消息内容不能为空")
    original = await container.chat_turns.repo.list(task_id, request_id=body.request_id)
    if not original:
        files = resolve_uploads(container.settings, body.attachment_ids)
        if files and body.attachment_delivery == "direct":
            task = await container.task_repo.get(task_id)
            await container.task_run_service.validate_direct_attachments(task, files)
    receipt = await container.chat_turns.repo.accept(
        task_id,
        account,
        request_id=body.request_id,
        revision=body.preferences_revision,
        observed_run_id=body.observed_run_id,
        content=content,
        attachment_ids=body.attachment_ids,
        attachment_delivery=body.attachment_delivery,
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
    chat_preference_account(request, container.settings)
    task = await container.task_repo.get(task_id)
    turns = await container.chat_turns.repo.list(task_id, request_id=request_id)
    return ok(
        {
            "run_id": task.run_id,
            "task_status": task.status,
            "paused": task.status in {"failed", "cancelled"} and bool(turns),
            "paused_reason": (
                "manual_stop" if task.status == "cancelled" else "previous_run_failed"
            )
            if task.status in {"failed", "cancelled"} and turns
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
    account = chat_preference_account(request, container.settings)
    receipt = await container.chat_turns.repo.withdraw(task_id, turn_id, account)
    await container.chat_turns.notify(task_id)
    return ok(receipt)


class TurnResume(BaseModel):
    retry_turn_id: uuid.UUID | None = None


@router.post("/tasks/{task_id}/turns/resume")
async def resume_turns(
    task_id: uuid.UUID, request: Request, container: Container = Depends(get_container)
):
    chat_preference_account(request, container.settings)
    await container.chat_turns.advance(task_id, resume=True)
    return await read_turns(task_id, request, container=container)
