"""Assistant follow-up is built in; external subscriptions remain owner-enabled."""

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
from sqlalchemy import or_, select

from flux.core.context.projection import redact_text
from flux.core.task_engine import pending
from flux.core.task_engine.repository import MessageDraft
from flux.core.task_engine.source_guard import ensure_task_source_usable
from flux.errors import ConflictError, SourceUnavailableError
from flux.models.task import PendingMessage, Task

log = logging.getLogger(__name__)


class Policy(BaseModel):
    enabled: bool
    rotate: bool = False
    file_signal: bool = False
    analyze_events: bool = False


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


def policy_for(t):
    policy = dict(t.wake_policy or {})
    if t.origin == "assistant":
        defaults = dict(
            enabled=True,
            marker=None,
            count=0,
            last=0,
            states={},
            file_signal=False,
            analyze_events=False,
        )
        defaults.update(policy)
        return defaults
    return policy


def active(t):
    policy = t.wake_policy or {}
    return bool(policy.get("enabled", t.origin == "assistant" or bool(policy)))


def view(t):
    policy = policy_for(t)
    return dict(
        file_signal=bool(policy.get("file_signal")),
        analyze_events=bool(policy.get("analyze_events")),
        enabled=active(t),
        supported=supported(t),
        delegation=t.origin == "assistant",
        signal="" if t.origin == "assistant" else signal_name(t.id),
        count=policy.get("count", 0),
        last=policy.get("last", 0),
        error=policy.get("error", ""),
    )


async def configure(c, tid, enabled, rotate=False, file_signal=False, analyze_events=False):
    secret = None
    async with pending.locked(c, tid) as (_, t, rows):
        if enabled and not supported(t):
            raise ConflictError("当前来源不支持后台唤醒")
        policy = policy_for(t)
        if enabled and t.origin == "assistant":
            if rotate or not policy.get("hook"):
                secret = secrets.token_urlsafe(32)
                policy["hook"] = hashlib.sha256(secret.encode()).hexdigest()
            policy.update(enabled=True, file_signal=False, analyze_events=analyze_events)
            if rotate or not analyze_events:
                policy.pop("analysis", None)
                policy.pop("started", None)
            if rotate:
                policy.pop("last_hook", None)
            t.wake_policy = policy
        elif enabled and (not active(t) or rotate):
            secret = secrets.token_urlsafe(32)
            marker = (
                None
                if t.origin == "assistant" or not file_signal
                else await asyncio.to_thread(observe, root(c, t), tid)
            )
            t.wake_policy = dict(
                enabled=True,
                marker=marker,
                count=0,
                last=0,
                states={},
                file_signal=file_signal and t.origin != "assistant",
                analyze_events=analyze_events and t.origin == "assistant",
                hook=hashlib.sha256(secret.encode()).hexdigest(),
            )
        if not enabled:
            if t.origin == "assistant":
                policy.update(enabled=False, analyze_events=False)
                for key in ("hook", "analysis", "started"):
                    policy.pop(key, None)
                t.wake_policy = policy
            else:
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
            .where(
                Task.origin == "chat",
                Task.team_job_id.is_(None),
                Task.id.in_(
                    select(PendingMessage.task_id)
                    .where(
                        PendingMessage.priority == -3,
                        PendingMessage.preparation["assistant"].as_string() == str(t.id),
                        (PendingMessage.state == "assigned")
                        | (
                            (PendingMessage.run_id == Task.run_id)
                            & PendingMessage.state.in_(("started", "dispatching"))
                        ),
                    )
                    .correlate(Task)
                ),
            )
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
            state in ("waiting_for_user_decision", "quiet")
            and previous.get(key) != token
            or daily
            and state
            in (
                "pending",
                "running",
                "waiting_for_user_decision",
                "quiet",
            )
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
    analyze = False
    message = None
    dispatch = False
    async with pending.locked(c, tid) as (s, t, rows):
        if not active(t) or not supported(t):
            return
        p = policy_for(t)
        if t.origin == "assistant":
            if p.get("analysis"):
                analyze = True
            else:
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
    if analyze:
        job = asyncio.create_task(analyze_event(c, tid))
        c.pending_jobs.add(job)
        job.add_done_callback(c.pending_jobs.discard)
    if message:
        from flux.core.context.projection import redacted_message

        await c.task_stream.publish(
            tid, "assistant_message", {"message": redacted_message(c, message)}
        )
    if dispatch:
        pending.schedule(c, tid)
        await pending.notify(c, tid)


async def tick(c):
    from flux.core.task_engine import delegations

    await delegations.recover(c)
    async with c.session_factory() as s:
        ids = list(
            await s.scalars(
                select(Task.id).where(
                    or_(Task.origin == "assistant", Task.wake_policy.is_not(None))
                )
            )
        )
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


def schedule_check(c, tid):
    job = asyncio.create_task(check(c, tid))
    c.pending_jobs.add(job)
    job.add_done_callback(c.pending_jobs.discard)


async def analyze_event(c, tid):
    """Serialize with interactive assistant replies. Never delegate or approve from callbacks."""
    import json

    from flux.core.context.projection import redacted_message
    from flux.core.model_gateway.base import ChatMessage

    service = c.assistant_coordinator
    lock = service.conversation_lock(tid)
    if lock.locked():
        return
    async with lock:
        async with pending.locked(c, tid) as (_, t, _rows):
            if not active(t):
                return
            p = policy_for(t)
            try:
                ensure_task_source_usable(t)
            except SourceUnavailableError:
                # 来源已移除：后台分析不调用模型，清掉待分析事件避免每轮重复报错。
                p.pop("analysis", None)
                p.pop("started", None)
                t.wake_policy = {**p, "error": "模型来源已被移除，重新选择后才能继续跟进"}
                return
            event = p.get("analysis")
            if not event or not p.get("analyze_events"):
                return
            if p.get("started"):
                if time.time() - p["started"] > 180:
                    p.pop("analysis", None)
                    p.pop("started", None)
                    t.wake_policy = {**p, "error": "上次分析中断，未重复调用模型"}
                return
            t.wake_policy = {**p, "started": time.time()}
        error = ""
        reply = ""
        sources = []
        try:
            history, _ = await c.task_repo.list_messages(tid, limit=20, visible_only=True)
            prompt = next(
                (m.content for m in reversed(history) if m.role == "user" and m.kind == "text"), ""
            )
            prior = [
                ref["task_id"]
                for m in reversed(history)
                if m.role == "assistant"
                for ref in (m.payload or {}).get("conversation_sources", [])
                if isinstance(ref, dict) and ref.get("task_id")
            ][:4]
            context = await service.context(t, redact_text(c, prompt), {}, prior)
            provider = await service.provider(service.preferences())
            turn = await asyncio.wait_for(
                c.assistant.respond(
                    description=redact_text(c, t.description),
                    message="继续跟进之前约定的监控目标。只汇报可核实的变化、阻塞或下一步。"
                    "不要描述触发过程，不能创建任务、审批或代替用户授权。"
                    "没有可靠新信息只回复 NO_UPDATE。",
                    context=json.dumps(context, ensure_ascii=False),
                    coordinator=True,
                    provider=provider,
                    history=[
                        ChatMessage(role=m.role, content=redact_text(c, m.content)[:1800])
                        for m in history
                        if m.kind == "text" and m.role in ("user", "assistant")
                    ],
                ),
                90,
            )
            reply = redact_text(c, turn.reply).strip()
            sources = [
                {"task_id": x["id"], "title": x["title"]}
                for x in context["conversations"]
                if x["id"] in turn.source_ids
            ][:5]
        except Exception:
            error = "分析失败，请检查助理模型设置和连接"
            log.warning("Assistant follow-up failed task=%s", tid)
        message = None
        async with pending.locked(c, tid) as (s, t, _rows):
            p = dict(t.wake_policy or {})
            if p.get("analysis") != event:
                return
            p.pop("analysis")
            p.pop("started", None)
            t.wake_policy = {**p, "error": error}
            if reply and reply != "NO_UPDATE":
                messages, _ = await c.task_repo._add_messages_in_session(
                    s,
                    tid,
                    [
                        MessageDraft(
                            role="assistant",
                            content=reply,
                            payload={"conversation_sources": sources, "proactive": True},
                        )
                    ],
                )
                message = messages[0]
        if message:
            await c.task_stream.publish(
                tid, "assistant_message", {"message": redacted_message(c, message)}
            )
