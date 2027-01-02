"""Conversation outbox. All mutations lock task first, then inspect the ordered rows."""

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager

from sqlalchemy import case, select

from flux.core.commerce.turns import _begin_write
from flux.core.task_engine.preparation import plan
from flux.errors import ConflictError, NotFoundError
from flux.models.agent_run import AgentRun
from flux.models.task import PendingMessage as Item
from flux.models.task import Task, TaskMessage, TaskTurn

log = logging.getLogger(__name__)
WAIT = ("queued", "preparing", "ready")
OPEN = (*WAIT, "held", "paused", "claimed", "dispatching", "unknown")


def supported(task):
    return (
        task.origin == "chat"
        and not getattr(task, "team_job_id", None)
        and task.model_source in (None, "native", "byok")
        and not task.offer_id
    )


def ordered(tid):
    return (
        select(Item)
        .where(Item.task_id == tid, Item.state.in_(OPEN))
        .order_by(case((Item.priority == 1, 0), (Item.priority == -1, 1), else_=2), Item.seq)
    )


@asynccontextmanager
async def locked(c, tid):
    async with c.session_factory() as s:
        await _begin_write(s)
        task = await s.get(Task, tid, with_for_update=True)
        if not task:
            raise NotFoundError("对话不存在")
        rows = list(await s.scalars(ordered(tid)))
        yield s, task, rows
        await s.commit()


async def notify(c, tid):
    try:
        await c.task_stream.publish(tid, "pending_changed", {})
    except Exception:
        log.warning("pending notification failed task=%s", tid, exc_info=True)


async def edit(c, tid, payload=None, withdraw=None, resume=False, pause=False):
    async with locked(c, tid) as (s, t, rows):
        if pause and not rows:
            return
        if not supported(t) and not (pause or withdraw):
            raise ConflictError("此对话不支持排队")
        if payload:
            mid = payload.client_message_id.strip()
            if mid.startswith(("team:", "wake-", "delegate:")):
                raise ConflictError("系统事件保留标识")
            old = await s.scalar(
                select(Item).where(Item.task_id == tid, Item.client_message_id == mid)
            )
            priority = int(payload.mode == "soft_priority")
            if old:
                if (old.content, old.attachments, old.priority) != (
                    payload.content.strip(),
                    payload.attachment_ids,
                    priority,
                ):
                    raise ConflictError("消息 ID 与原内容不一致")
                return old.seq
            if t.status != "running" or not t.run_id:
                raise ConflictError("仅执行中可排队")
            item = Item(
                task_id=tid,
                client_message_id=mid,
                content=payload.content.strip(),
                attachments=payload.attachment_ids,
                priority=priority,
                state="paused" if any(x.state == "paused" for x in rows) else "queued",
                launch_key=uuid.uuid4().hex,
            )
            s.add(item)
            await s.flush()
        elif withdraw is not None:
            row = next((x for x in rows if x.seq == withdraw), None)
            if not row or row.priority < 0 or row.state not in (*WAIT, "paused"):
                raise ConflictError("已领取或已撤回")
            row.state = "withdrawn"
        else:
            if resume and t.status not in ("completed", "failed", "cancelled"):
                raise ConflictError("请先完成当前轮次")
            for x in rows:
                if pause and x.state == "claimed":
                    x.state = "held"
                if resume and x.state == "held":
                    if x.run_id or await s.get(AgentRun, x.launch_key):
                        raise ConflictError("已有 Run，不能重复启动")
                    x.state = "claimed"
                    t.status = "pending"
                    t.run_id = None
                if pause and x.state in WAIT:
                    x.state = "paused"
                if resume and x.state == "paused":
                    x.state = "queued"
                    x.predecessor = t.run_id
    await notify(c, tid)
    if not pause:
        schedule(c, tid)
    return item.seq if payload else None


async def snapshot(c, tid):
    async with c.session_factory() as s:
        t = await s.get(Task, tid)
        if not t or not supported(t):
            return {"supported": False, "items": []}
        rows = await s.scalars(ordered(tid))
        return {
            "supported": True,
            "items": [
                dict(
                    seq=x.seq,
                    client_message_id=x.client_message_id,
                    withdrawable=x.priority >= 0 and x.state in (*WAIT, "paused"),
                    mode="soft_priority"
                    if x.priority == 1
                    else "wake"
                    if x.priority == -2
                    else "assignment"
                    if x.priority == -3
                    else "team_report"
                    if x.priority < 0
                    else "queue",
                    state="paused"
                    if t.status == "waiting_for_user_decision" or x.state in ("held", "unknown")
                    else x.state,
                )
                for x in rows
            ],
        }


async def claim(s, t, key):
    # Called inside TurnRepository.accept, before the task is reopened.
    rows = list(await s.scalars(ordered(t.id)))
    if any(x.state in ("held", "claimed", "dispatching", "unknown") for x in rows):
        raise ConflictError("队首正在接棒")
    if not key:
        if rows and eligible(t, rows[0]):
            raise ConflictError("请等待队首接棒")
        return
    if not rows or rows[0].launch_key != key or not eligible(t, rows[0]):
        raise ConflictError("队首已改变")
    row = rows[0]
    row.predecessor = t.run_id
    row.state = "claimed"


def eligible(t, row):
    return (
        supported(t)
        and row.state in WAIT
        and (
            t.status == "completed"
            or (
                t.status in ("failed", "cancelled")
                and row.predecessor
                and row.predecessor == t.run_id
            )
        )
    )


async def reserve_foreground(c, task, run_id):
    # A manual /start must never take over an accepted automatic turn.
    async with locked(c, task.id) as (session, current, rows):
        if (
            current.run_id != task.run_id
            or current.status != task.status
            or any(x.state in ("claimed", "held", "unknown", "dispatching") for x in rows)
        ):
            raise ConflictError("当前轮次已改变")
        initial = await session.scalar(
            select(Item).where(
                Item.task_id == task.id, Item.state == "assigned", Item.priority == -3
            )
        )
        if initial:
            initial.run_id = run_id
            initial.state = "started"
        current.run_id = run_id
        current.status = "running"
    return current


class AlreadyReserved(ConflictError):
    """Another worker owns the only permitted dispatch."""


async def reserve(c, tid, key, run_input=None):
    async with locked(c, tid) as (s, t, rows):
        row = next((x for x in rows if x.launch_key == key), None)
        if (
            not row
            or row.state != "claimed"
            or not supported(t)
            or t.status != "pending"
            or t.run_id
        ):
            raise AlreadyReserved("该轮已领取或停止")
        turn = await s.scalar(
            select(TaskTurn).where(TaskTurn.task_id == tid, TaskTurn.client_message_id == key)
        )
        if not turn or turn.run_id:
            raise AlreadyReserved("该轮已启动")
        if run_input is not None:
            s.add(run_input)
        turn.run_id = row.run_id = t.run_id = key
        t.status = "running"
        row.state = "dispatching"
    return t


async def dispatched(c, tid, key):
    async with locked(c, tid) as (_, t, rows):
        for x in rows:
            if x.launch_key == key and x.state in ("dispatching", "unknown"):
                x.state = "started"
    await notify(c, tid)
    schedule(c, tid)


def schedule(c, tid):
    job = asyncio.create_task(drive(c, tid))
    c.pending_jobs.add(job)
    job.add_done_callback(c.pending_jobs.discard)


async def drive(c, tid):
    try:
        await step(c, tid)
    except Exception:
        log.exception("pending handoff failed task=%s", tid)


async def step(c, tid):
    async with locked(c, tid) as (s, t, rows):
        if not rows:
            return
        if not supported(t):
            for x in rows:
                if x.state in WAIT:
                    x.state = "paused"
            return
        for x in rows:
            if x.state == "preparing" and x.deadline <= time.time():
                x.state = "ready"
            if x.state in ("unknown", "dispatching"):
                if await s.get(AgentRun, x.run_id):
                    x.state = "started"
                    schedule(c, tid)
                elif t.status != "running":
                    x.state = "unknown"
                return
        row = next((x for x in rows if x.state == "claimed"), rows[0])
        root = (
            t.workspace_root
            or (c.settings.workspace_root if t.agent_id else None)
            or c.settings.dsh_workspace
        )
        if t.status == "running":
            preparing = next((x for x in rows if x.state == "preparing"), None)
            if preparing:
                return
            row = next((x for x in rows if x.priority == 1 and x.state == "queued"), None)
            if not row:
                return
            row.state = "preparing"
            row.deadline = time.time() + 4
            prepare = True
        else:
            prepare = False
            if row.state != "claimed" and not eligible(t, row):
                if t.status in ("failed", "cancelled"):
                    for x in rows:
                        if x.state in WAIT:
                            x.state = "paused"
                return
            last = await s.scalar(
                select(TaskMessage)
                .where(TaskMessage.task_id == tid, TaskMessage.kind == "run_finished")
                .order_by(TaskMessage.seq.desc())
                .limit(1)
            )
            if (
                row.state != "claimed"
                and t.status == "completed"
                and (not last or (last.payload or {}).get("run_id") != t.run_id)
            ):
                return
    if prepare:
        await notify(c, tid)
        try:
            result = await asyncio.wait_for(asyncio.to_thread(plan, root, row.content), 2)
        except Exception:
            result = {}
        async with locked(c, tid) as (_, _, items):
            for x in items:
                if x.seq == row.seq and x.state == "preparing":
                    x.preparation = result
                    x.state = "ready"
        await notify(c, tid)
        schedule(c, tid)
        return
    from flux.api.v1.tasks import launch_pending

    context = ""
    if last:
        context = "上一轮结果（仅作参考）：" + last.content[-4000:]
    if row.priority == 1:
        try:
            fresh = await asyncio.wait_for(
                asyncio.to_thread(plan, root, row.content, row.preparation), 2
            )
            context += "\n当前工作区只读参考：" + json.dumps(fresh, ensure_ascii=False)
        except Exception:
            pass
    try:
        await launch_pending(c, t, row, context)
    except AlreadyReserved:
        return
    except Exception:
        async with locked(c, tid) as (session, current, items):
            for x in items:
                if x.seq != row.seq:
                    continue
                if x.state == "claimed" and current.status == "pending":
                    x.state = "held"
                    current.status = "failed"
                elif x.state in WAIT and current.status != "running" and items[0].seq == x.seq:
                    x.state = "paused"
                elif x.state == "dispatching" and not await session.get(AgentRun, x.run_id):
                    x.state = "unknown"
                elif x.state == "dispatching":
                    x.state = "started"
        await notify(c, tid)
        raise


async def recover(c):
    async with c.session_factory() as s:
        ids = list(await s.scalars(select(Item.task_id).where(Item.state.in_(OPEN)).distinct()))
    for tid in ids:
        schedule(c, tid)
