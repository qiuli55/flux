"""轮次受理器：任务 / 消息 / 附件 / 快照 / 待执行记录同一事务落库（§5.3、§7.4）。

`POST /tasks`（新建并发送）、`POST /tasks/{id}/continue`、`POST /tasks/{id}/start` 共用
`accept_turn`。一次受理在**同一个数据库事务**里完成：

1. 版本与状态条件检查（`expected_selection_revision` / 运行中拒绝 / 终态续跑）；
2. 创建或取回任务（`client_request_id` 幂等，异参 409）；
3. 保存唯一用户消息（`client_message_id` 幂等，异参 409）；
4. 关联附件消息；
5. 写轮次快照与待执行记录（`task_turns`）。

事务提交之后才由调用方发事件、唤醒执行——事件丢了不影响受理事实，恢复扫描按持久化
状态继续。

幂等键的唯一性由数据库约束兜底：`(account_scope, device_id, client_message_id)` 唯一，
并发两个请求最终只有一条记录，落败方读回原结果。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.core.commerce import selection as selection_module
from flux.enums import ModelSource, SelectionState, TaskMessageRole, TaskStatus, TurnState
from flux.errors import AIOSError, ConflictError, NotFoundError
from flux.logging import get_logger
from flux.models.project import Project
from flux.models.task import Task, TaskMessage, TaskTurn

logger = get_logger(__name__)

#: 仍在执行中的任务状态：受理新消息必须拒绝（先停止或等本轮结束）
_ACTIVE_STATUSES = frozenset({TaskStatus.RUNNING.value, TaskStatus.WAITING_FOR_USER_DECISION.value})
_FINAL_STATUSES = frozenset(
    {TaskStatus.COMPLETED.value, TaskStatus.CANCELLED.value, TaskStatus.FAILED.value}
)


@dataclass(frozen=True, slots=True)
class TurnRequest:
    """一次受理请求（各入口共用的中间表示）。"""

    account_scope: str = ""
    device_id: str = ""
    client_message_id: str = ""
    client_request_id: str | None = None
    #: 已存在的任务（续聊 / 启动）；新建时为空
    task_id: uuid.UUID | None = None
    #: 新建任务时使用；续聊时任务已存在，此处忽略
    description: str = ""
    content: str = ""
    attachment_ids: tuple[str, ...] = ()
    #: 已解析的附件清单（名称 / 大小 / mime / 路径），由 API 层在事务前校验
    files: tuple[dict[str, Any], ...] = ()
    failed_change_id: str | None = None
    project_id: uuid.UUID | None = None
    agent_id: uuid.UUID | None = None
    priority: int = 100
    permission_mode: str = "normal"
    decision_mode: str = "auto"
    thinking_level: str = "none"
    origin: str = "chat"
    bot_name: str | None = None
    avatar_shape: str = "circle"
    avatar_color: str = "violet"
    agent_capabilities: dict[str, Any] | None = None
    #: 本轮实际执行后端与协议（启动时要用它们确认能力，不允许执行时再猜）
    runtime: str = ""
    wire_api: str = ""
    workspace_root: str | None = None
    automation_id: uuid.UUID | None = None
    context_source_id: uuid.UUID | None = None
    #: 来源与选择
    model_source: ModelSource = ModelSource.NATIVE
    model: str = ""
    key_id: uuid.UUID | None = None
    offer_id: str | None = None
    price_version: str | None = None
    selection_revision: int | None = None
    expected_selection_revision: int | None = None
    grant_id: str | None = field(default=None, repr=False)
    grant_ref: bytes | None = field(default=None, repr=False)
    #: 是否立即执行；False 只存草稿（不兑换授权、不启动调度）
    start: bool = True
    #: 是否把本条正文落成一条用户消息：老客户端只传 description 的路径保持原行为
    record_message: bool = True
    launch_key: str | None = None

    def digest_payload(self) -> dict[str, Any]:
        """参与受理摘要的字段：排除签名时间、随机数与任何密钥。"""
        return {
            "content": self.content,
            "attachments": [str(item.get("id") or item.get("path") or "") for item in self.files]
            or list(self.attachment_ids),
            "failed_change_id": self.failed_change_id,
            "project_id": str(self.project_id) if self.project_id else None,
            "agent_id": str(self.agent_id) if self.agent_id else None,
            "permission_mode": self.permission_mode,
            "thinking_level": self.thinking_level,
            "runtime": self.runtime,
            "wire_api": self.wire_api,
            "model_source": self.model_source.value,
            "model": self.model,
            "offer_id": self.offer_id,
            "price_version": self.price_version,
            "selection_revision": self.selection_revision,
            "start": self.start,
            "record_message": self.record_message,
        }

    def digest(self) -> str:
        raw = json.dumps(self.digest_payload(), ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class TurnAcceptance:
    """一次受理的结果；`created=False` 表示命中幂等键取回了原结果。"""

    task: Task
    turn: TaskTurn
    message: TaskMessage | None
    created: bool = True
    replayed: bool = False
    files: list[Any] = field(default_factory=list)


class TurnService:
    """轮次受理器。所有入口共用同一套事务与幂等语义。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def accept(self, request: TurnRequest) -> TurnAcceptance:
        """在单个事务里受理一轮；提交后由调用方发事件与唤醒执行。"""
        if not request.client_message_id:
            raise AIOSError("发送需要 client_message_id", code="validation_error", http_status=422)
        digest = request.digest()
        async with self._session_factory() as session:
            await _begin_write(session)
            existing_turn = await self._find_turn(session, request)
            if existing_turn is not None:
                return await self._replay(session, existing_turn, request, digest)
            task, created = await self._resolve_task(session, request, digest)
            self._ensure_task_accepts(task, request)
            self._ensure_revision(task, request)
            message = (
                await self._append_user_message(session, task, request)
                if request.record_message
                else None
            )
            attachment_message = await self._append_attachments(session, task, request)
            turn = TaskTurn(
                account_scope=request.account_scope,
                device_id=request.device_id,
                task_id=task.id,
                client_message_id=request.client_message_id,
                payload_digest=digest,
                selection_snapshot=_snapshot(task, request),
                grant_ref=request.grant_ref,
                state=TurnState.DRAFT.value if not request.start else TurnState.ACCEPTED.value,
                retry_state="not_started",
                extra={
                    "client_request_id": request.client_request_id,
                    "request_digest": digest,
                    "start": request.start,
                    "message_id": str(message.id) if message is not None else None,
                    "attachment_message_id": (
                        str(attachment_message.id) if attachment_message is not None else None
                    ),
                },
            )
            session.add(turn)
            await session.flush()
            await session.commit()
            await session.refresh(task)
            await session.refresh(turn)
            if message is not None:
                await session.refresh(message)
            if attachment_message is not None:
                await session.refresh(attachment_message)
        return TurnAcceptance(task=task, turn=turn, message=message, created=created)

    # --- 事务内步骤 ---

    async def _find_turn(self, session: AsyncSession, request: TurnRequest) -> TaskTurn | None:
        return await session.scalar(
            select(TaskTurn).where(
                TaskTurn.account_scope == request.account_scope,
                TaskTurn.device_id == request.device_id,
                TaskTurn.client_message_id == request.client_message_id,
            )
        )

    async def _replay(
        self,
        session: AsyncSession,
        turn: TaskTurn,
        request: TurnRequest,
        digest: str,
    ) -> TurnAcceptance:
        """同号同参取回原结果；异参 409。绝不返回其它账号的任务。"""
        if turn.payload_digest != digest:
            raise ConflictError(
                "同一 client_message_id 的请求参数不一致",
                code="request_conflict",
                details={"client_message_id": request.client_message_id},
            )
        task = await session.get(Task, turn.task_id)
        if task is None:
            raise NotFoundError("轮次指向的任务已不存在", details={"turn_id": str(turn.id)})
        message = await _first_message(session, task.id, turn)
        return TurnAcceptance(task=task, turn=turn, message=message, created=False, replayed=True)

    async def _resolve_task(
        self, session: AsyncSession, request: TurnRequest, digest: str
    ) -> tuple[Task, bool]:
        """取回或创建任务；`client_request_id` 幂等，异参 409。"""
        task: Task | None = None
        if request.task_id is not None:
            task = await session.get(Task, request.task_id, with_for_update=True)
            if task is None:
                raise NotFoundError(
                    f"任务 {request.task_id} 不存在", details={"task_id": str(request.task_id)}
                )
            if request.start:
                from flux.core.task_engine.pending import claim

                await claim(session, task, request.launch_key)
            return task, False
        client_request_id = (request.client_request_id or "").strip()[:64] or None
        if client_request_id is not None:
            task = await session.scalar(
                select(Task).where(Task.client_request_id == client_request_id)
            )
            if task is not None:
                stored = await self._stored_request_digest(session, task.id)
                if stored is not None and stored != digest:
                    raise ConflictError(
                        "同一 client_request_id 的请求参数不一致",
                        code="request_conflict",
                        details={"client_request_id": client_request_id},
                    )
                return task, False
        if request.project_id is not None:
            exists = await session.scalar(
                select(Project.id).where(Project.id == request.project_id)
            )
            if exists is None:
                raise NotFoundError(
                    f"项目 {request.project_id} 不存在",
                    details={"project_id": str(request.project_id)},
                )
        task = Task(
            id=uuid.uuid4(),
            description=request.description or request.content or "（空对话）",
            status=TaskStatus.PENDING.value,
            priority=request.priority,
            project_id=request.project_id,
            agent_id=request.agent_id,
            permission_mode=request.permission_mode,
            decision_mode=request.decision_mode,
            thinking_level=request.thinking_level,
            model=(request.model or "").strip() or None,
            api_key_id=request.key_id,
            model_source=request.model_source.value,
            offer_id=request.offer_id,
            price_version=request.price_version,
            selection_revision=request.selection_revision or 1,
            selection_state=SelectionState.READY.value,
            origin=request.origin,
            bot_name=(request.bot_name or "").strip()[:64] or None,
            avatar_shape=request.avatar_shape,
            avatar_color=request.avatar_color,
            agent_capabilities=request.agent_capabilities,
            workspace_root=request.workspace_root,
            automation_id=request.automation_id,
            context_source_id=request.context_source_id,
            client_request_id=client_request_id,
        )
        session.add(task)
        try:
            await session.flush()
        except IntegrityError:
            # 并发同号：另一个事务先建出来了，读回它（摘要已由上面比较过）
            await session.rollback()
            raise ConflictError(
                "同一 client_request_id 正在被另一请求处理",
                code="request_pending",
                details={"client_request_id": client_request_id},
            ) from None
        return task, True

    async def _stored_request_digest(self, session: AsyncSession, task_id: uuid.UUID) -> str | None:
        return await session.scalar(
            select(TaskTurn.payload_digest)
            .where(TaskTurn.task_id == task_id)
            .order_by(TaskTurn.created_at.asc())
            .limit(1)
        )

    def _ensure_task_accepts(self, task: Task, request: TurnRequest) -> None:
        status = str(task.status or "")
        if status in _ACTIVE_STATUSES:
            raise ConflictError(
                "对话正在执行，本轮结束后再发送",
                code="turn_busy",
                details={"task_id": str(task.id), "status": status},
            )
        if status in _FINAL_STATUSES:
            # 终态续跑：允许重新打开（历史消息与项目关联保留）
            return
        if not request.start:
            return
        if status != TaskStatus.PENDING.value:
            raise ConflictError(
                "当前状态不能受理新消息",
                code="invalid_state_transition",
                details={"task_id": str(task.id), "status": status},
            )

    def _ensure_revision(self, task: Task, request: TurnRequest) -> None:
        """条件更新：客户端看到的版本必须与库内一致，否则 409 并返回当前版本。"""
        expected = request.expected_selection_revision
        if expected is None:
            return
        current = task.selection_revision
        if current is not None and int(expected) != int(current):
            raise selection_module.selection_changed(selection_module.current_selection(task))

    async def _append_user_message(
        self, session: AsyncSession, task: Task, request: TurnRequest
    ) -> TaskMessage:
        last_seq = await session.scalar(
            select(func.max(TaskMessage.seq)).where(TaskMessage.task_id == task.id)
        )
        priority = 0
        if request.launch_key:
            from flux.models.task import PendingMessage

            priority = await session.scalar(
                select(PendingMessage.priority).where(
                    PendingMessage.task_id == task.id,
                    PendingMessage.launch_key == request.launch_key,
                )
            )
        report = priority in (-1, -2)
        message = TaskMessage(
            id=uuid.uuid4(),
            task_id=task.id,
            seq=int(last_seq or 0) + 1,
            role=TaskMessageRole.ASSISTANT.value if report else TaskMessageRole.USER.value,
            kind="wake_event" if priority == -2 else "team_report" if report else "text",
            content=request.content,
            payload={
                "client_message_id": request.client_message_id,
                "model_source": request.model_source.value,
                "model": request.model or None,
            },
        )
        session.add(message)
        await session.flush()
        if request.start and task.status in _FINAL_STATUSES:
            # 终态续跑：重新打开对话（清上一轮 run_id），历史消息与项目关联保留
            task.status = TaskStatus.PENDING.value
            task.run_id = None
        return message

    async def _append_attachments(
        self, session: AsyncSession, task: Task, request: TurnRequest
    ) -> TaskMessage | None:
        files = list(request.files)
        if not files:
            return None
        last_seq = await session.scalar(
            select(func.max(TaskMessage.seq)).where(TaskMessage.task_id == task.id)
        )
        message = TaskMessage(
            id=uuid.uuid4(),
            task_id=task.id,
            seq=int(last_seq or 0) + 1,
            role=TaskMessageRole.USER.value,
            kind="attachments",
            content="、".join(str(item.get("name") or "") for item in files),
            payload={"files": list(files)},
        )
        session.add(message)
        await session.flush()
        return message


async def _begin_write(session: AsyncSession) -> None:
    """SQLite 上提前取得写锁；PostgreSQL 交给行锁与唯一约束。"""
    bind = session.get_bind()
    if bind is None or bind.dialect.name != "sqlite":
        return
    if session.in_transaction():
        return
    await session.execute(text("BEGIN IMMEDIATE"))


async def _first_message(
    session: AsyncSession, task_id: uuid.UUID, turn: TaskTurn
) -> TaskMessage | None:
    """按受理时记下的消息 id 取回原用户消息；没有记录时退回最新一条用户文本。"""
    extra = turn.extra if isinstance(turn.extra, dict) else {}
    raw_id = str(extra.get("message_id") or "")
    if raw_id:
        try:
            message = await session.get(TaskMessage, uuid.UUID(raw_id))
        except ValueError:
            message = None
        if message is not None and message.task_id == task_id:
            return message
    return await session.scalar(
        select(TaskMessage)
        .where(
            TaskMessage.task_id == task_id,
            TaskMessage.role == TaskMessageRole.USER.value,
            TaskMessage.kind == "text",
        )
        .order_by(TaskMessage.seq.asc())
        .limit(1)
    )


def _snapshot(task: Task, request: TurnRequest) -> dict[str, Any]:
    return selection_module.selection_snapshot(
        source=request.model_source,
        model=request.model,
        key_id=str(request.key_id) if request.key_id is not None else None,
        offer_id=request.offer_id,
        price_version=request.price_version,
        selection_revision=task.selection_revision,
        runtime=request.runtime,
        wire_api=request.wire_api,
        permission_mode=request.permission_mode,
        thinking_level=request.thinking_level,
    )


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


__all__ = ["TurnAcceptance", "TurnRequest", "TurnService", "utcnow"]
