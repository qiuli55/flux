"""Durable acceptance and claiming of follow-up turns."""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from flux.core.agent_runtime.run_repository import is_terminal, utcnow
from flux.core.attachment_store import resolve_uploads
from flux.core.context.projection import redacted_message
from flux.core.task_engine.repository import MessageDraft
from flux.enums import TaskOrigin, TaskStatus
from flux.errors import ConflictError, NotFoundError
from flux.logging import get_logger
from flux.models.agent_run import AgentRun
from flux.models.chat_turn import ChatPreference, TaskTurn
from flux.models.task import Task, TaskMessage

logger = get_logger(__name__)

_FINAL = {TaskStatus.COMPLETED.value, TaskStatus.CANCELLED.value, TaskStatus.FAILED.value}
_PENDING = {"pending", "waiting_interrupt"}


def _request_fingerprint(
    content: str, attachments: list[str], run_id: str | None, delivery: str
) -> str:
    encoded = json.dumps([content, attachments, run_id, delivery], ensure_ascii=False).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


_PREFERENCE_DEFAULT = {"send_while_running": "queue", "revision": 0}


def _preference(row: ChatPreference | None) -> dict[str, Any]:
    if row is None:
        return dict(_PREFERENCE_DEFAULT)
    return {"send_while_running": row.send_while_running, "revision": row.revision}


def _move(turn: TaskTurn, state: str, reason: str | None = None) -> None:
    turn.state = state
    turn.reason = reason
    turn.revision += 1


class ChatTurnRepository:
    def __init__(self, session_factory) -> None:
        self._sessions = session_factory

    async def preference(self, account: str) -> dict:
        async with self._sessions() as session:
            return _preference(
                await session.scalar(
                    select(ChatPreference).where(ChatPreference.account == account)
                )
            )

    async def set_preference(self, account: str, mode: str, revision: int) -> dict:
        try:
            async with self._sessions.begin() as session:
                if revision == 0:
                    session.add(
                        ChatPreference(account=account, send_while_running=mode, revision=1)
                    )
                    await session.flush()
                else:
                    changed = await session.execute(
                        update(ChatPreference)
                        .where(
                            ChatPreference.account == account, ChatPreference.revision == revision
                        )
                        .values(send_while_running=mode, revision=revision + 1)
                    )
                    if not changed.rowcount:
                        raise ConflictError(
                            "发送设置已更新，请先同步", code="chat_preferences_changed"
                        )
        except IntegrityError as exc:
            raise ConflictError(
                "发送设置已更新，请先同步", code="chat_preferences_changed"
            ) from exc
        return {"send_while_running": mode, "revision": revision + 1}

    @staticmethod
    async def _lock_task(session, task_id: uuid.UUID) -> Task:
        # UPDATE obtains the same task lock on PostgreSQL and starts a write
        # transaction on SQLite before inspecting any mutable state.
        locked = await session.execute(
            update(Task).where(Task.id == task_id).values(updated_at=Task.updated_at)
        )
        if not locked.rowcount:
            raise NotFoundError("对话不存在")
        task = await session.get(Task, task_id)
        if task.origin != TaskOrigin.CHAT.value:
            raise ConflictError("当前对话不能使用待发送队列")
        return task

    async def accept(
        self,
        task_id: uuid.UUID,
        account: str,
        *,
        request_id: uuid.UUID,
        revision: int,
        observed_run_id: str | None,
        content: str,
        attachment_ids: list[str],
        attachment_delivery: str = "reference",
        cloud_preference: dict | None = None,
    ) -> dict:
        async with self._sessions.begin() as session:
            task = await self._lock_task(session, task_id)
            existing = await session.scalar(
                select(TaskTurn).where(
                    TaskTurn.task_id == task_id, TaskTurn.request_id == request_id
                )
            )
            fingerprint = _request_fingerprint(
                content,
                attachment_ids,
                observed_run_id,
                attachment_delivery,
            )
            if existing is not None:
                if existing.account != account or existing.request_fingerprint != fingerprint:
                    raise ConflictError("这条重试请求与原消息不一致")
                return existing.receipt()
            preference = (
                cloud_preference
                if cloud_preference is not None
                else _preference(
                    await session.scalar(
                        select(ChatPreference)
                        .where(ChatPreference.account == account)
                        .with_for_update()
                    )
                )
            )
            if revision != preference["revision"]:
                raise ConflictError(
                    "发送设置已更新，请同步后重试",
                    code="chat_preferences_changed",
                    details=preference,
                )
            target = (
                observed_run_id
                if preference["send_while_running"] == "interrupt"
                and task.status == TaskStatus.RUNNING.value
                and task.run_id == observed_run_id
                else None
            )
            position = await session.scalar(
                select(func.max(TaskTurn.position)).where(TaskTurn.task_id == task_id)
            )
            turn = TaskTurn(
                id=uuid.uuid4(),
                task_id=task_id,
                account=account,
                request_id=request_id,
                position=(position or 0) + 1,
                content=content,
                request_fingerprint=fingerprint,
                attachment_ids=attachment_ids,
                attachment_delivery=attachment_delivery,
                effective_mode=preference["send_while_running"],
                preferences_revision=revision,
                observed_run_id=observed_run_id,
                target_run_id=target,
                state="waiting_interrupt" if target else "pending",
                reason="waiting_safe_point" if target else None,
                revision=1,
            )
            session.add(turn)
            await session.flush()
            return turn.receipt()

    async def list(self, task_id: uuid.UUID, *, request_id: uuid.UUID | None = None) -> list[dict]:
        statement = select(TaskTurn).where(TaskTurn.task_id == task_id)
        if request_id:
            statement = statement.where(TaskTurn.request_id == request_id)
        else:
            statement = statement.where(TaskTurn.state.not_in(("completed", "withdrawn")))
        async with self._sessions() as session:
            return [
                turn.receipt()
                for turn in await session.scalars(statement.order_by(TaskTurn.position))
            ]

    async def revision(self, task_id: uuid.UUID) -> int:
        async with self._sessions() as session:
            return int(
                await session.scalar(
                    select(func.sum(TaskTurn.revision)).where(TaskTurn.task_id == task_id)
                )
                or 0
            )

    async def withdraw(self, task_id: uuid.UUID, turn_id: uuid.UUID, account: str) -> dict:
        async with self._sessions.begin() as session:
            await self._lock_task(session, task_id)
            turn = await session.get(TaskTurn, turn_id)
            if turn is None or turn.task_id != task_id or turn.account != account:
                raise NotFoundError("待发送消息不存在")
            if turn.state in _PENDING:
                _move(turn, "withdrawn")
                turn.attachment_ids = []
            return turn.receipt()

    async def claim(
        self,
        task_id: uuid.UUID,
        *,
        finished_run_id: str | None = None,
        resume: bool = False,
        retry_turn_id: uuid.UUID | None = None,
    ) -> dict | None:
        async with self._sessions.begin() as session:
            task = await self._lock_task(session, task_id)
            if task.pending_agent_id is not None or task.status not in _FINAL:
                return None

            if task.run_id != finished_run_id:
                return None
            safe_interrupt = False
            if task.run_id is not None:
                prior = await session.get(AgentRun, task.run_id)
                safe_interrupt = prior is not None and prior.finish_reason == "followup_interrupt"
                if task.status == TaskStatus.COMPLETED.value or safe_interrupt:
                    # Check the result message from the exact predecessor.
                    finished = await session.scalar(
                        select(TaskMessage)
                        .where(TaskMessage.task_id == task_id, TaskMessage.kind == "run_finished")
                        .order_by(TaskMessage.seq.desc())
                        .limit(1)
                    )
                    if not finished or (finished.payload or {}).get("run_id") != task.run_id:
                        return None
            if task.status != TaskStatus.COMPLETED.value and not (resume or safe_interrupt):
                return None
            if retry_turn_id:
                turn = await session.get(TaskTurn, retry_turn_id)
                if turn is None or turn.task_id != task_id or turn.state != "failed":
                    raise ConflictError("该消息已变更，无法重试")
            else:
                turn = await session.scalar(
                    select(TaskTurn)
                    .where(TaskTurn.task_id == task_id, TaskTurn.state.in_(_PENDING))
                    .order_by(TaskTurn.position)
                    .limit(1)
                )
            if turn is None:
                return None

            run_id = uuid.uuid4().hex
            turn.run_id = run_id
            _move(turn, "starting")
            task.run_id = run_id
            task.status = TaskStatus.PENDING.value
            await session.flush()
            return turn.receipt()

    async def finish(self, task_id: uuid.UUID, run_id: str, state: str, reason: str | None = None):
        async with self._sessions.begin() as session:
            await self._lock_task(session, task_id)
            turn = await session.scalar(
                select(TaskTurn).where(TaskTurn.task_id == task_id, TaskTurn.run_id == run_id)
            )
            if turn is not None and turn.state in {"starting", "running"}:
                _move(turn, state, reason)
                return turn.receipt()
            return None

    async def mark_running(self, task_id: uuid.UUID, run_id: str) -> None:
        async with self._sessions.begin() as session:
            await session.execute(
                update(TaskTurn)
                .where(
                    TaskTurn.task_id == task_id,
                    TaskTurn.run_id == run_id,
                    TaskTurn.state == "starting",
                )
                .values(state="running", revision=TaskTurn.revision + 1)
            )

    async def interrupt_targets(self, live_run_ids: tuple[str, ...]) -> list[str]:
        async with self._sessions() as session:
            return list(
                await session.scalars(
                    select(TaskTurn.target_run_id)
                    .join(Task, Task.id == TaskTurn.task_id)
                    .where(
                        TaskTurn.state == "waiting_interrupt",
                        TaskTurn.target_run_id.in_(live_run_ids),
                        Task.status == TaskStatus.RUNNING.value,
                        Task.run_id == TaskTurn.target_run_id,
                    )
                    .distinct()
                )
            )

    async def waiting_tasks(self) -> list[uuid.UUID]:
        async with self._sessions() as session:
            return list(
                await session.scalars(
                    select(TaskTurn.task_id)
                    .join(Task, Task.id == TaskTurn.task_id)
                    .outerjoin(AgentRun, AgentRun.id == Task.run_id)
                    .where(
                        TaskTurn.state.in_(_PENDING),
                        or_(
                            Task.status == TaskStatus.COMPLETED.value,
                            and_(
                                Task.status == TaskStatus.CANCELLED.value,
                                AgentRun.finish_reason == "followup_interrupt",
                            ),
                        ),
                    )
                    .distinct()
                )
            )

    async def recover_unknown_starts(self) -> None:
        cutoff = utcnow() - timedelta(minutes=2)
        async with self._sessions() as session:
            stale = list(
                await session.execute(
                    select(TaskTurn.task_id, TaskTurn.run_id)
                    .join(Task, Task.id == TaskTurn.task_id)
                    .where(
                        TaskTurn.state == "starting",
                        TaskTurn.updated_at < cutoff,
                        Task.status == TaskStatus.PENDING.value,
                        Task.run_id == TaskTurn.run_id,
                    )
                )
            )
        for task_id, run_id in stale:
            await self.launch_failed(task_id, run_id, reason="start_outcome_unknown")

    async def launch_failed(
        self,
        task_id: uuid.UUID,
        run_id: str,
        *,
        reason: str = "launch_failed",
    ) -> None:
        async with self._sessions.begin() as session:
            task = await self._lock_task(session, task_id)
            turn = await session.scalar(
                select(TaskTurn).where(TaskTurn.task_id == task_id, TaskTurn.run_id == run_id)
            )
            if turn is None or turn.state != "starting":
                return
            if reason == "start_outcome_unknown" and (
                task.status != TaskStatus.PENDING.value or task.run_id != run_id
            ):
                return
            _move(turn, "failed", reason)
            if task.status == TaskStatus.PENDING.value and task.run_id in (None, run_id):
                task.status = TaskStatus.FAILED.value
                task.run_id = None


class ChatTurnService:
    def __init__(self, container) -> None:
        self._container = container
        self.repo = ChatTurnRepository(container.session_factory)
        self.followup_interrupts: dict[str, Callable[[], Awaitable[None]]] = {}

    async def notify(self, task_id: uuid.UUID) -> None:
        await self._container.task_stream.publish(task_id, "turns_updated", {})

    async def advance(
        self,
        task_id: uuid.UUID,
        *,
        resume: bool = False,
        retry_turn_id: uuid.UUID | None = None,
    ) -> None:
        container = self._container
        task = await container.task_repo.get(task_id)
        if task.status not in _FINAL:
            return
        if task.run_id is not None:
            run = await container.run_repo.get(task.run_id)
            if run is None or not is_terminal(run.status):
                return
            # Detached terminal sessions are separate from the SDK process.
            # Ensure their cleanup also completes before permitting a successor.
            await container.terminal.stop_run_sessions(task.run_id)
            if await container.terminal.has_active_run_sessions(task.run_id):
                return
            await self.repo.finish(task_id, task.run_id, task.status)
        turn = await self.repo.claim(
            task_id,
            resume=resume,
            retry_turn_id=retry_turn_id,
            finished_run_id=task.run_id,
        )
        if turn is None:
            return
        await self.notify(task_id)
        run_id = turn["run_id"]
        try:
            task = await container.task_repo.get(task_id)
            files = resolve_uploads(container.settings, turn["attachment_ids"])
            direct = files if turn["attachment_delivery"] == "direct" else []
            if direct:
                await container.task_run_service.validate_direct_attachments(task, direct)
            turn_id = uuid.UUID(turn["turn_id"])
            message_id = uuid.uuid5(turn_id, "message")
            attachments_id = uuid.uuid5(turn_id, "attachments")
            drafts = [
                MessageDraft(
                    role="user",
                    content=turn["content"],
                    message_id=message_id,
                    payload={"turn_id": str(turn_id), "attachment_ids": turn["attachment_ids"]},
                )
            ]
            if files:
                drafts.append(
                    MessageDraft(
                        role="user",
                        kind="attachments",
                        content="、".join(file.name for file in files),
                        payload={"files": [file.to_dict() for file in files]},
                        message_id=attachments_id,
                    )
                )
            drafts = [
                draft
                for draft in drafts
                if await container.task_repo.get_message(task_id, draft.message_id) is None
            ]
            for message in await container.task_repo.add_messages(task_id, drafts):
                await container.task_stream.publish(
                    task_id, "user_message", {"message": redacted_message(container, message)}
                )
            followup = turn["content"] or "请查看本轮附件"
            await container.task_run_service.start(
                task,
                followup=followup,
                reserved_run_id=run_id,
                attachment_references=files,
                **({"direct_attachments": direct} if direct else {}),
            )
            # It may have already completed in a fast runner. The guarded write
            # below must not turn a terminal row back into a running row.
            await self.repo.mark_running(task_id, run_id)
        except Exception:
            await self.repo.launch_failed(task_id, run_id)
            logger.warning("待发送轮次无法启动 task=%s run=%s", task_id, run_id, exc_info=True)
        await self.notify(task_id)

    async def poll_forever(self, stopped: asyncio.Event) -> None:
        while not stopped.is_set():
            try:
                await self.repo.recover_unknown_starts()
                if self.followup_interrupts:
                    targets = await self.repo.interrupt_targets(tuple(self.followup_interrupts))
                    for run_id in targets:
                        if interrupt := self.followup_interrupts.pop(run_id, None):
                            await interrupt()
                tasks = await self.repo.waiting_tasks()
            except Exception:
                logger.warning("读取待发送轮次失败", exc_info=True)
                tasks = []
            for task_id in tasks:
                if stopped.is_set():
                    return
                try:
                    await self.advance(task_id)
                except (ConflictError, NotFoundError):
                    continue
                except Exception:
                    logger.warning("恢复待发送轮次失败 task=%s", task_id, exc_info=True)
            with suppress(asyncio.TimeoutError):
                await asyncio.wait_for(stopped.wait(), timeout=1)
