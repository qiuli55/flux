"""One revocable capability per conversation. No webhook body enters a prompt."""

import hashlib
import secrets
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from flux.api.deps import get_container
from flux.core.task_engine import pending, wake
from flux.core.task_engine.repository import MessageDraft
from flux.models.task import PendingMessage, Task, TaskMessage

router = APIRouter()


def authorize(t, token):
    expected = (t.wake_policy or {}).get("hook") if t else None
    if not expected or not secrets.compare_digest(
        expected, hashlib.sha256(token.encode()).hexdigest()
    ):
        raise HTTPException(401, "Invalid or disabled wake subscription")


@router.post("/tasks/{tid}/wake/events", status_code=202)
async def receive(tid: uuid.UUID, request: Request, c=Depends(get_container)):
    prefix, _, token = request.headers.get("authorization", "").partition(" ")
    event = request.headers.get("idempotency-key", "").strip()
    if prefix.lower() != "bearer" or not token:
        raise HTTPException(401, "Missing wake token")
    if not event or len(event) > 128:
        raise HTTPException(400, "Idempotency-Key required (1–128 characters)")
    async with c.session_factory() as s:
        authorize(await s.get(Task, tid), token)
    message = None
    async with pending.locked(c, tid) as (s, t, rows):
        authorize(t, token)
        if not wake.supported(t):
            raise HTTPException(409, "Conversation no longer supports wake")
        p = dict(t.wake_policy)
        eid = uuid.uuid5(tid, "notification:" + p["hook"] + ":" + event)
        key = f"wake-{eid.hex}"
        if t.origin == "assistant":
            existing = await s.get(TaskMessage, eid)
        else:
            existing = await s.scalar(
                select(PendingMessage).where(
                    PendingMessage.task_id == tid, PendingMessage.client_message_id == key
                )
            )
        if existing:
            return {"duplicate": True, "state": getattr(existing, "state", "accepted")}
        if (
            p.get("analysis")
            or time.time() - p.get("last_hook", 0) < 60
            or any(x.priority == -2 for x in rows)
        ):
            raise HTTPException(429, "Retry this event later", headers={"Retry-After": "60"})
        if t.origin == "assistant":
            messages, _ = await c.task_repo._add_messages_in_session(
                s,
                tid,
                [
                    MessageDraft(
                        role="assistant",
                        message_id=eid,
                        kind="wake_event",
                        content="监控事件",
                        payload={"proactive": True},
                    )
                ],
            )
            message = messages[0]
            state = "queued"
            if p.get("analyze_events"):
                p["analysis"] = str(eid)
            else:
                p["digest"] = 0
        else:
            item = wake.enqueue(s, t, rows, key)
            state = item.state
        t.wake_policy = {
            **p,
            "last_hook": int(time.time()),
            "last": int(time.time()),
            "count": p["count"] + 1,
        }
    if message:
        wake.schedule_check(c, tid)
    else:
        pending.schedule(c, tid)
        await pending.notify(c, tid)
    return {"duplicate": False, "state": state}
