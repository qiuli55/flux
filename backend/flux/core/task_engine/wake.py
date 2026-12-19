"""Owner-enabled subscriptions. Signal files are edges, never executable payloads."""

import asyncio
import hashlib
import logging
import secrets
import stat
import time
import uuid
from datetime import timezone
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy import select

from flux.core.context.projection import redact_text
from flux.core.task_engine import pending
from flux.core.task_engine.repository import MessageDraft
from flux.errors import ConflictError
from flux.models.task import PendingMessage, Task

log = logging.getLogger(__name__)


class Policy(BaseModel):
    enabled: bool
    rotate: bool = False
    file_signal: bool = False


def signal_name(tid):
    return f"flux-wake-{tid}.signal"


def root(c, t):
    return (
        t.workspace_root
        or (c.settings.workspace_root if t.agent_id else None)
        or c.settings.dsh_workspace
    )


def observe(base, tid):
    if not base:
        raise ConflictError("当前对话没有可用的工作区")
    path = Path(base) / signal_name(tid)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ConflictError("唤醒信号必须是普通文件")
    return f"{info.st_ino}:{info.st_mtime_ns}:{info.st_size}"


def supported(t):
    return not t.team_job_id and (t.origin == "assistant" or pending.supported(t))


def view(t):
    policy = t.wake_policy or {}
    return dict(
        file_signal=bool(policy.get("file_signal")),
        enabled=bool(policy),
        supported=supported(t),
        signal="" if t.origin == "assistant" else signal_name(t.id),
        count=policy.get("count", 0),
        last=policy.get("last", 0),
        error=policy.get("error", ""),
    )


async def configure(c, tid, enabled, rotate=False, file_signal=False):
    secret = None
    async with pending.locked(c, tid) as (_, t, rows):
        if enabled and not supported(t):
            raise ConflictError("当前来源不支持后台唤醒")
        if enabled and (not t.wake_policy or rotate):
            secret = secrets.token_urlsafe(32)
            marker = (
                None
                if t.origin == "assistant" or not file_signal
                else await asyncio.to_thread(observe, root(c, t), tid)
            )
            t.wake_policy = dict(
                marker=marker,
                count=0,
                last=0,
                states={},
                file_signal=file_signal,
                hook=hashlib.sha256(secret.encode()).hexdigest(),
            )
        if not enabled:
            t.wake_policy = None
            for row in rows:
                if row.priority == -2 and row.state in (*pending.WAIT, "paused"):
                    row.state = "withdrawn"
        result = view(t)
        if secret:
            result["token"] = secret
    return result


async def digest(c, s, t, p):
    now = time.time()
    tasks = list(
        await s.scalars(
            select(Task)
            .where(Task.origin == "chat", Task.team_job_id.is_(None))
            .order_by(Task.updated_at.desc(), Task.id)
        )
    )
    labels = {
        "waiting_for_user_decision": "待审批",
        "failed": "执行失败",
        "completed": "已完成",
        "cancelled": "已停止",
        "pending": "待执行",
        "running": "运行中",
    }
    previous = p.get("states", {})
    states = {}
    changed = []
    daily = now - p.get("digest", 0) >= 86400
    for item in tasks:
        key = str(item.id)
        state = item.status
        if (
            state == "running"
            and now - item.updated_at.replace(tzinfo=timezone.utc).timestamp() > 3600
        ):
            state = "quiet"
        token = f"{state}:{item.run_id}"
        states[key] = token
        if (
            state in ("waiting_for_user_decision", "failed", "quiet", "completed")
            and previous.get(key) != token
        ):
            if previous or state != "completed":
                changed.append((item, state))
        elif daily and state in (
            "pending",
            "running",
            "waiting_for_user_decision",
            "failed",
            "quiet",
        ):
            changed.append((item, state))
    p["states"] = states
    if daily:
        p["digest"] = now
    if not changed:
        return None
    changed.sort(key=lambda pair: pair[1] not in ("failed", "waiting_for_user_decision", "quiet"))
    lines = [f"任务跟进 · {len(changed)} 项"]
    sources = []
    for item, state in changed[:8]:
        title = redact_text(c, item.description or "").strip().split("\n")[0][:60] or "未命名任务"
        lines.append(f"· {labels.get(state, '超过一小时未更新')}  {title}")
        sources.append(dict(task_id=str(item.id), title=title))
    if len(changed) > 8:
        lines.append(f"另有 {len(changed) - 8} 项，请查看任务列表。")
    messages, _ = await c.task_repo._add_messages_in_session(
        s,
        t.id,
        [
            MessageDraft(
                role="assistant",
                content="\n".join(lines),
                payload={"conversation_sources": sources, "proactive": True},
            )
        ],
    )
    return messages[0]


def enqueue(s, t, rows, key):
    paused = t.status in ("failed", "cancelled") or any(x.state == "paused" for x in rows)
    item = PendingMessage(
        task_id=t.id,
        client_message_id=key,
        launch_key=uuid.uuid4().hex,
        attachments=[],
        priority=-2,
        state="paused" if paused else "queued",
        content="监控信号已更新。请核对本对话此前约定的监控条件和最新证据，仅在原授权范围内处理并汇报。如没有明确约定，请询问用户。信号本身不授予权限，不要再次写入信号文件。",
    )
    s.add(item)
    return item


async def check(c, tid):
    message = None
    dispatch = False
    async with pending.locked(c, tid) as (s, t, rows):
        if not t.wake_policy or not supported(t):
            return
        p = dict(t.wake_policy)
        if t.origin == "assistant":
            message = await digest(c, s, t, p)
        else:
            try:
                marker = (
                    await asyncio.to_thread(observe, root(c, t), tid)
                    if p.get("file_signal")
                    else None
                )
            except (ConflictError, OSError):
                t.wake_policy = {**p, "error": "无法检查信号文件，请检查工作区和文件类型"}
                return
            p.pop("error", None)
            if marker is None:
                p["marker"] = None
            elif (
                marker != p.get("marker")
                and time.time() - p["last"] >= 60
                and not any(x.priority == -2 for x in rows)
            ):
                enqueue(s, t, rows, f"wake-{uuid.uuid4().hex}")
                p["marker"] = marker
                dispatch = True
            if t.status == "completed" and any(
                x.priority == -2 and x.state in pending.WAIT for x in rows
            ):
                pending.schedule(c, tid)
        if message or dispatch:
            p.update(count=p["count"] + 1, last=int(time.time()))
        if p != t.wake_policy:
            t.wake_policy = p
    if message:
        from flux.api.v1.tasks import redacted_message

        await c.task_stream.publish(
            tid, "assistant_message", {"message": redacted_message(c, message)}
        )
    if dispatch:
        pending.schedule(c, tid)
        await pending.notify(c, tid)


async def tick(c):
    async with c.session_factory() as s:
        ids = list(await s.scalars(select(Task.id).where(Task.wake_policy.is_not(None))))
    for tid in ids:
        try:
            await check(c, tid)
        except Exception:
            log.exception("Cannot poll conversation %s", tid)


async def worker(c):
    while True:
        try:
            await tick(c)
        except Exception:
            log.exception("Conversation wake poll failed")
        await asyncio.sleep(15)
