"""tasks 表的读写入口（主规格 §11.2）。

本增量把 Task Engine 从进程内字典切到数据库，任务状态的唯一权威是 tasks 表。
任务对话消息（task_messages）同库同事务写入：聊天记录跨进程重启不丢。
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from flux.core.context.projection import (
    sanitize_assistant_message_fields,
    sanitize_assistant_value,
)
from flux.enums import (
    DecisionMode,
    DecisionStatus,
    PermissionMode,
    TaskMessageRole,
    TaskOrigin,
    TaskStatus,
)
from flux.errors import BadRequestError, ConflictError, NotFoundError
from flux.logging import get_logger
from flux.models.agent_run import AgentRun
from flux.models.chat_turn import TaskTurn
from flux.models.project import Project
from flux.models.run_trace import RunTraceItem
from flux.models.task import Task, TaskMessage

logger = get_logger(__name__)


@dataclass(frozen=True)
class MessageDraft:
    """待写入的一条任务消息（seq 由仓储在同一事务里分配）。"""

    role: str
    content: str
    kind: str = "text"
    payload: dict[str, Any] | None = None
    message_id: uuid.UUID | None = None


@dataclass(frozen=True)
class ConversationSummary:
    """一条对话的列表项：任务本身 + 消息条数 + 最后一条消息的时间与摘录。

    助理需要「一眼看完全部对话」：逐条再查消息会退化成 N+1，所以在仓储里
    用一次分组聚合 + 一次回连把统计一次取齐。
    """

    task: Task
    message_count: int
    last_message_at: datetime | None
    last_message: str | None


class TaskRepository:
    """tasks 表的读写入口（主规格 §11.2）。

    每次调用自开一个会话并提交，即「一次调用一个工作单元」。
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        #: 消息落库后的上下文摄入钩子（Container 装配 `ContextIngestor`；单测可不装）。
        #: 入参：task_id、当前 run_id（可能为 None）、刚写入的消息列表。
        self._message_ingestor: (
            Callable[[Any, str | None, Sequence[TaskMessage]], Awaitable[None]] | None
        ) = None
        #: assistant 正文 / payload 的落库消毒来源（Container 传 Settings；单测可不装）。
        #: 只去掉未完成密钥前缀并打码 Bearer 令牌，完整字面量仍按既有约定留在库里。
        self._assistant_sanitizer_source: Any | None = None

    def set_message_ingestor(
        self,
        ingestor: Callable[[Any, str | None, Sequence[TaskMessage]], Awaitable[None]] | None,
    ) -> None:
        """装配用户/助手消息的上下文摄入钩子（issue #3：产品主循环也要进 step 日志）。"""
        self._message_ingestor = ingestor

    def set_assistant_sanitizer_source(self, source: Any | None) -> None:
        """装配 assistant 落库消毒的字面量来源（Container 负责传 Settings）。"""
        self._assistant_sanitizer_source = source

    def _sanitize_assistant_fields(
        self, content: str, payload: dict[str, Any] | None
    ) -> tuple[str, dict[str, Any] | None]:
        # 未注入来源时也要消毒：内置规则（Bearer / JWT / PEM / `sk-` 等）不依赖
        # Settings 字面量清单；`projection_literals(None)` 返回 `()`，配置字面量前缀
        # 在无清单时无法识别属预期，完整字面量仍按既有约定留在库里。
        return sanitize_assistant_message_fields(self._assistant_sanitizer_source, content, payload)

    def _sanitize_assistant_value(self, value: Any) -> Any:
        return sanitize_assistant_value(self._assistant_sanitizer_source, value)

    async def create(
        self,
        *,
        task_id: uuid.UUID,
        description: str,
        priority: int,
        project_id: uuid.UUID | None,
        agent_id: uuid.UUID | None,
        decision_mode: DecisionMode = DecisionMode.AUTO,
        permission_mode: PermissionMode = PermissionMode.NORMAL,
        thinking_level: str = "none",
        model: str | None = None,
        api_key_id: uuid.UUID | None = None,
        origin: TaskOrigin = TaskOrigin.CHAT,
        bot_name: str | None = None,
        avatar_shape: str = "circle",
        avatar_color: str = "violet",
        agent_capabilities: dict[str, Any] | None = None,
        workspace_root: str | None = None,
        automation_id: uuid.UUID | None = None,
        context_source_id: uuid.UUID | None = None,
        client_request_id: str | None = None,
        initial_attachment: MessageDraft | None = None,
    ) -> Task:
        """写入一条 pending 任务。project_id 指向不存在的项目时抛 NotFoundError。

        与 agent_id 的边界校验保持同一语义：合法 UUID 但不存在的关联实体一律 404，
        而不是留给数据库外键去抛约束错误（那会退化成 400，同一类问题两种错误码）。

        `model` / `api_key_id` 是任务级模型选择；`api_key_id=None` 表示原生模型。
        """
        async with self._session_factory() as session:
            if project_id is not None:
                exists = await session.scalar(select(Project.id).where(Project.id == project_id))
                if exists is None:
                    raise NotFoundError(
                        f"项目 {project_id} 不存在", details={"project_id": str(project_id)}
                    )
            task = Task(
                id=task_id,
                description=description,
                status=TaskStatus.PENDING.value,
                priority=priority,
                project_id=project_id,
                agent_id=agent_id,
                decision_mode=str(decision_mode),
                permission_mode=str(permission_mode),
                thinking_level=str(thinking_level),
                model=(model or "").strip() or None,
                api_key_id=api_key_id,
                origin=str(origin),
                bot_name=(bot_name or "").strip()[:64] or None,
                avatar_shape=avatar_shape,
                avatar_color=avatar_color,
                agent_capabilities=agent_capabilities,
                workspace_root=workspace_root,
                automation_id=automation_id,
                context_source_id=context_source_id,
                client_request_id=(client_request_id or "").strip()[:64] or None,
            )
            session.add(task)
            if client_request_id or initial_attachment is not None:
                await session.flush()
            attachment = None
            if initial_attachment is not None:
                attachment = TaskMessage(
                    task_id=task_id,
                    seq=1,
                    role=initial_attachment.role,
                    kind=initial_attachment.kind,
                    content=initial_attachment.content,
                    payload=initial_attachment.payload,
                )
                session.add(attachment)
            await self._commit(session)
            if attachment is not None:
                await session.refresh(attachment)
            # created_at 由数据库 server_default 生成：离开会话前取回，响应体才能带上真实时间
            await session.refresh(task)
        if attachment is not None:
            await self._ingest_messages(task_id, None, [attachment])
        return task

    async def get_by_client_request_id(self, client_request_id: str) -> Task | None:
        """按客户端幂等键查询已有任务；未命中返回 None。"""
        clean = client_request_id.strip()[:64]
        if not clean:
            return None
        async with self._session_factory() as session:
            return await session.scalar(select(Task).where(Task.client_request_id == clean))

    async def create_idempotent(
        self,
        *,
        client_request_id: str | None = None,
        **kwargs: Any,
    ) -> tuple[Task, bool]:
        """幂等创建任务：同 client_request_id 并发冲突时回查并返回已有任务（created=False）。"""
        clean = (client_request_id or "").strip()[:64] or None
        if clean is not None:
            existing = await self.get_by_client_request_id(clean)
            if existing is not None:
                return existing, False
        try:
            task = await self.create(client_request_id=clean, **kwargs)
            return task, True
        except IntegrityError:
            if clean is not None:
                existing = await self.get_by_client_request_id(clean)
                if existing is not None:
                    return existing, False
            raise

    async def get(self, task_id: uuid.UUID) -> Task:
        """不存在时抛 NotFoundError（消息含 task_id）。"""
        async with self._session_factory() as session:
            task = await session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            return task

    async def list(
        self,
        *,
        project_id: uuid.UUID | None = None,
        status: TaskStatus | None = None,
        origin: TaskOrigin | None = None,
        limit: int = 50,
    ) -> list[Task]:
        """按创建时间倒序列出任务；project_id / status / origin 为可选过滤条件（列表页用）。"""
        statement = select(Task).order_by(Task.created_at.desc(), Task.id.desc()).limit(limit)
        if project_id is not None:
            statement = statement.where(Task.project_id == project_id)
        if status is not None:
            statement = statement.where(Task.status == status.value)
        if origin is not None:
            statement = statement.where(Task.origin == origin.value)
        async with self._session_factory() as session:
            return list(await session.scalars(statement))

    async def list_conversations(
        self,
        *,
        project_id: uuid.UUID | None = None,
        status: TaskStatus | None = None,
        origin: TaskOrigin | None = None,
        keyword: str | None = None,
        search_messages: bool = False,
        search_terms: Sequence[str] = (),
        include_assistant: bool = True,
        limit: int = 50,
    ) -> list[ConversationSummary]:
        """对话列表 + 每条的消息条数 / 最后消息时间与摘录（助理通读全部对话用）。

        统计走「分组聚合子查询 + 回连最后一条消息」，整页一次查询取齐，不做 N+1；
        排序按「最后一条消息时间优先、没有消息时用创建时间」。
        """
        stats = (
            select(
                TaskMessage.task_id.label("task_id"),
                func.count(TaskMessage.id).label("message_count"),
                func.max(TaskMessage.seq).label("last_seq"),
            )
            .group_by(TaskMessage.task_id)
            .subquery()
        )
        last = aliased(TaskMessage)
        statement = (
            select(
                Task,
                func.coalesce(stats.c.message_count, 0),
                last.created_at,
                last.content,
            )
            .outerjoin(stats, stats.c.task_id == Task.id)
            .outerjoin(last, and_(last.task_id == Task.id, last.seq == stats.c.last_seq))
            .order_by(func.coalesce(last.created_at, Task.created_at).desc(), Task.id.desc())
            .limit(limit)
        )
        if project_id is not None:
            statement = statement.where(Task.project_id == project_id)
        if status is not None:
            statement = statement.where(Task.status == status.value)
        if origin is not None:
            statement = statement.where(Task.origin == origin.value)
        if not include_assistant:
            statement = statement.where(Task.origin != TaskOrigin.ASSISTANT.value)
        terms = tuple(search_terms) or ((keyword.strip(),) if keyword and keyword.strip() else ())
        if terms:
            matches = [Task.description.icontains(term, autoescape=True) for term in terms]
            if search_messages:
                matches.append(
                    select(TaskMessage.id)
                    .where(
                        TaskMessage.task_id == Task.id,
                        TaskMessage.kind.in_(("text", "summary", "final", "run_finished")),
                        or_(
                            *(
                                TaskMessage.content.icontains(term, autoescape=True)
                                for term in terms
                            )
                        ),
                    )
                    .exists()
                )
            statement = statement.where(or_(*matches))
        async with self._session_factory() as session:
            rows = await session.execute(statement)
            return [
                ConversationSummary(
                    task=task,
                    message_count=int(count or 0),
                    last_message_at=last_at,
                    last_message=content,
                )
                for task, count, last_at, content in rows.all()
            ]

    async def set_status(self, task_id: uuid.UUID, status: TaskStatus) -> Task:
        """不存在时抛 NotFoundError。"""
        async with self._session_factory() as session:
            task = await session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            task.status = status.value
            await self._commit(session)
            return task

    async def set_decision_mode(self, task_id: uuid.UUID, mode: DecisionMode) -> Task:
        """切换任务级决策策略（文档 §5）：只影响后续遇到的决策点，不改历史记录。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.decision_mode = str(mode)
            await self._commit(session)
            return task

    async def set_permission_mode(self, task_id: uuid.UUID, mode: PermissionMode) -> Task:
        """切换对话级权限模式：只影响下一轮 Run（正在跑的 Run 按启动时快照跑完）。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.permission_mode = str(mode)
            await self._commit(session)
            return task

    async def set_thinking_level(self, task_id: uuid.UUID, level: str) -> Task:
        """切换思考档位：只影响下一轮 Run（本轮按启动时快照跑完）。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.thinking_level = str(level)
            await self._commit(session)
            return task

    async def set_agent(self, task_id: uuid.UUID, agent_id: uuid.UUID) -> Task:
        """切换执行该任务的 Agent：只影响后续 Run，不改历史消息与决策记录。

        换 Agent 时清掉任务级模型覆盖：旧 Agent 的模型/密钥不一定在新 Agent 的支持列表里。
        直接切换（空闲时）会一并作废已排队的切换目标。
        """
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.agent_id = agent_id
            task.model = None
            task.api_key_id = None
            task.pending_agent_id = None
            await self._commit(session)
            return task

    async def set_pending_agent(self, task_id: uuid.UUID, agent_id: uuid.UUID) -> Task:
        """记下「本轮结束后要切到哪个 Agent」，当前 Agent 与模型保持不变。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.pending_agent_id = agent_id
            await self._commit(session)
            return task

    async def clear_pending_agent(self, task_id: uuid.UUID) -> Task:
        """撤销排队切换（用户在生效前改回原 Agent，或目标已不可用）。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.pending_agent_id = None
            await self._commit(session)
            return task

    async def apply_pending_agent(self, task_id: uuid.UUID) -> tuple[Task, uuid.UUID | None]:
        """把排队目标落成当前 Agent；没有排队时原样返回（None）。

        与 `set_agent` 同一口径：换人即清任务级模型覆盖，避免旧 Agent 的模型
        在新 Agent 上不可用。返回值第二项是本次实际应用的 Agent id。
        """
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            pending = task.pending_agent_id
            if pending is None:
                return task, None
            task.agent_id = pending
            task.pending_agent_id = None
            task.model = None
            task.api_key_id = None
            await self._commit(session)
            return task, pending

    async def set_model(
        self,
        task_id: uuid.UUID,
        model: str | None,
        api_key_id: uuid.UUID | None = None,
    ) -> Task:
        """设置任务级模型选择；`api_key_id=None` 表示原生模型，`model=None` 表示回默认。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.model = (model or "").strip() or None
            task.api_key_id = api_key_id if task.model else None
            await self._commit(session)
            return task

    async def set_confirmation(self, task_id: uuid.UUID, confirmation: dict[str, Any]) -> Task:
        """写入需求确认（P0-06）。整体覆盖：确认卡的权威副本就是最后一次写入的那份。

        assistant 生成的确认项与回复同源，落库前去掉未完成密钥前缀；用户自己提交的
        确认（actor=user）保持原文。
        """
        if confirmation.get("actor") == "assistant":
            confirmation = self._sanitize_assistant_value(confirmation)
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.confirmation = confirmation
            await self._commit(session)
            return task

    async def set_run_id(self, task_id: uuid.UUID, run_id: str | None) -> Task:
        """记下该任务触发的 DSH Run（P0-05），Run 终态靠它回写任务状态。

        传 None 是"撤回预登记"——起 Run 失败时用它把任务退回"还没执行"的状态。
        """
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.run_id = run_id
            await self._commit(session)
            return task

    async def reserve_run(
        self,
        task: Task,
        run_id: str,
        *,
        queued: bool = False,
        retry: bool = False,
    ) -> Task:
        """Claim the run slot using the task state the caller actually validated."""
        async with self._session_factory() as session:
            if queued and (task.status != TaskStatus.PENDING.value or task.run_id != run_id):
                raise ConflictError("待发送轮次已无法启动")
            if not queued and task.run_id and not retry:
                raise ConflictError("对话已有正在启动或执行的轮次")
            changed = await session.execute(
                update(Task)
                .where(Task.id == task.id, Task.run_id == task.run_id, Task.status == task.status)
                .values(run_id=run_id, status=TaskStatus.RUNNING.value)
            )
            if not changed.rowcount:
                raise ConflictError("对话执行状态已变化，请刷新后重试")
            if task.run_id and task.run_id != run_id:
                await session.execute(
                    update(TaskTurn)
                    .where(
                        TaskTurn.task_id == task.id,
                        TaskTurn.run_id == task.run_id,
                        TaskTurn.state.in_(("running", "starting")),
                    )
                    .values(run_id=run_id, revision=TaskTurn.revision + 1)
                )
            await session.commit()
            return await self._require(session, task.id)

    async def release_failed_start(
        self,
        task_id: uuid.UUID,
        run_id: str,
        previous_status: str,
    ) -> None:
        async with self._session_factory.begin() as session:
            await session.execute(
                update(Task)
                .where(
                    Task.id == task_id,
                    Task.run_id == run_id,
                    Task.status == TaskStatus.RUNNING.value,
                )
                .values(run_id=None, status=previous_status)
            )

    async def mark_interrupted_start(self, task_id: uuid.UUID, run_id: str) -> None:
        async with self._session_factory.begin() as session:
            await session.execute(
                update(Task)
                .where(
                    Task.id == task_id,
                    Task.run_id == run_id,
                    Task.status == TaskStatus.RUNNING.value,
                )
                .values(status=TaskStatus.FAILED.value)
            )

    async def reopen(self, task_id: uuid.UUID) -> Task:
        """把终态对话重新打开：清掉上一轮 run_id、状态回到 pending。

        同一对话的后续消息靠它续跑；历史消息、确认卡与项目关联都保留。
        """
        async with self._session_factory() as session:
            changed = await session.execute(
                update(Task)
                .where(Task.id == task_id, Task.status.in_(("completed", "failed", "cancelled")))
                .values(status=TaskStatus.PENDING.value, run_id=None)
            )
            if not changed.rowcount:
                await self._require(session, task_id)
                raise ConflictError("对话已启动另一轮，请刷新后重试")
            await session.commit()
            return await self._require(session, task_id)

    async def get_by_run_id(self, run_id: str) -> Task | None:
        """按 DSH Run 反查任务；没有对应任务时返回 None（Run 可以是独立发起的）。"""
        async with self._session_factory() as session:
            return await session.scalar(select(Task).where(Task.run_id == run_id))

    # --- 决策点（文档 §5）---

    async def raise_decision(self, task_id: uuid.UUID, decision: dict[str, Any]) -> Task:
        """追加一条决策点记录。读取与写入在同一会话里完成，避免并发下丢记录。

        决策点由 assistant / Agent 生成，与审批卡 / 决策消息同源：落库前同样去掉
        未完成密钥前缀（完整字面量仍保持原文，投影层再统一打码）。
        """
        decision = self._sanitize_assistant_value(decision)
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.decisions = [*(task.decisions or []), decision]
            await self._commit(session)
            return task

    async def resolve_decision(
        self,
        task_id: uuid.UUID,
        decision_id: str,
        *,
        status: DecisionStatus,
        chosen: str | None,
        note: str | None,
        resolved_at: str,
    ) -> tuple[Task, dict[str, Any]]:
        """把某条决策点置为终态；返回任务与更新后的记录。决策点不存在时抛 NotFoundError。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            records = list(task.decisions or [])
            updated: dict[str, Any] | None = None
            for index, record in enumerate(records):
                if isinstance(record, dict) and record.get("id") == decision_id:
                    updated = {
                        **record,
                        "status": str(status),
                        "chosen": chosen,
                        "note": (note or "").strip() or None,
                        "resolved_at": resolved_at,
                    }
                    records[index] = updated
                    break
            if updated is None:
                raise NotFoundError(
                    f"决策点 {decision_id} 不存在",
                    details={"task_id": str(task_id), "decision_id": decision_id},
                )
            task.decisions = records
            await self._commit(session)
            return task, updated

    async def _require(self, session: AsyncSession, task_id: uuid.UUID) -> Task:
        task = await session.get(Task, task_id)
        if task is None:
            raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
        return task

    # --- 任务对话消息（task_messages）---

    async def add_messages(
        self,
        task_id: uuid.UUID,
        drafts: Sequence[MessageDraft],
        *,
        delegated_task: Task | None = None,
    ) -> list[TaskMessage]:
        """向任务追加一批消息，返回落库后的消息（seq 连续、含 created_at）。

        整批消息在同一事务里写入：一轮对话（用户消息 + 助手回复）要么都落库、要么都不落，
        不会出现"只存了用户那句、回复丢了"的半个回合。任务不存在时抛 NotFoundError。
        """
        async with self._session_factory() as session:
            task = await session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            run_id = task.run_id
            last_seq = await session.scalar(
                select(func.max(TaskMessage.seq)).where(TaskMessage.task_id == task_id)
            )
            seq = int(last_seq or 0)
            created: list[TaskMessage] = []
            for draft in drafts:
                seq += 1
                content = draft.content
                payload = draft.payload
                if draft.role == TaskMessageRole.ASSISTANT.value and draft.kind != "screenshot":
                    # 所有 assistant 落库路径的共同入口：审批卡、决策、DSH 收尾、摘要、
                    # 计划 / 设计 / 交付 / 产物卡片与微信助手回复都从这里过。
                    # 截图消息例外：payload 是机器生成的真实 PNG data_url，密钥前缀消毒
                    # 会误伤高熵 base64，导致会话里的图片预览损坏。
                    content, payload = self._sanitize_assistant_fields(content, payload)
                message = TaskMessage(
                    id=draft.message_id or uuid.uuid4(),
                    task_id=task_id,
                    seq=seq,
                    role=draft.role,
                    kind=draft.kind,
                    content=content,
                    payload=payload,
                )
                session.add(message)
                created.append(message)
            if delegated_task is not None:
                session.add(delegated_task)
            await self._commit(session)
            if delegated_task is not None:
                await session.refresh(delegated_task)
            for message in created:
                # 同 create()：created_at 来自 server_default，离开会话前取回
                await session.refresh(message)
        await self._ingest_messages(task_id, run_id, created)
        return created

    async def _ingest_messages(
        self, task_id: uuid.UUID, run_id: str | None, messages: Sequence[TaskMessage]
    ) -> None:
        """消息已提交后触发摄入；钩子失败只记 warning，绝不影响消息落库结果。"""
        ingestor = self._message_ingestor
        if ingestor is None:
            return
        try:
            await ingestor(task_id, run_id, messages)
        except Exception:  # noqa: BLE001 - 上下文摄入是旁路，不能连坐对话写入
            logger.warning("消息上下文摄入失败 task=%s", task_id, exc_info=True)

    async def list_messages(
        self, task_id: uuid.UUID, *, limit: int = 30, before: int | None = None
    ) -> tuple[list[TaskMessage], bool]:
        """按 seq 升序返回一段消息，以及"是否还有更早的消息"。

        `before` 是向上懒加载的游标：只取 seq < before 的消息。
        默认取最新的一段——先按 seq 倒序多取一条判 has_more，再翻回升序给调用方。
        """
        async with self._session_factory() as session:
            if await session.get(Task, task_id) is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            statement = select(TaskMessage).where(TaskMessage.task_id == task_id)
            if before is not None:
                statement = statement.where(TaskMessage.seq < before)
            rows = list(
                await session.scalars(statement.order_by(TaskMessage.seq.desc()).limit(limit + 1))
            )
        has_more = len(rows) > limit
        window = rows[:limit]
        window.reverse()
        return window, has_more

    async def assistant_search_messages(
        self, task_id: uuid.UUID, terms: Sequence[str], kinds: Sequence[str], *, limit: int = 2
    ) -> list[TaskMessage]:
        if not terms:
            return []
        statement = (
            select(TaskMessage)
            .where(
                TaskMessage.task_id == task_id,
                TaskMessage.kind.in_(kinds),
                or_(*(TaskMessage.content.icontains(term, autoescape=True) for term in terms)),
            )
            .order_by(TaskMessage.seq.desc())
            .limit(limit)
        )
        async with self._session_factory() as session:
            return list(await session.scalars(statement))

    async def get_message(self, task_id: uuid.UUID, message_id: uuid.UUID) -> TaskMessage | None:
        """按 id 取任务内的单条消息（不属于该任务时返回 None）。

        安全输入卡要按消息定位：用户填完密钥后，服务端得先确认这张卡片确实属于
        当前任务、且类型是 secure_input，才允许落库。
        """
        async with self._session_factory() as session:
            if await session.get(Task, task_id) is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            return await session.scalar(
                select(TaskMessage).where(
                    TaskMessage.task_id == task_id, TaskMessage.id == message_id
                )
            )

    async def messages_of_kind(self, task_id: uuid.UUID, kind: str) -> list[TaskMessage]:
        """取任务里某一类型的全部消息（seq 升序）。

        安全输入的去重靠它：每张卡片最多被提交一次，回执以 kind + payload.message_id
        标定；这类消息数量极少，不设分页。
        """
        async with self._session_factory() as session:
            if await session.get(Task, task_id) is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            rows = await session.scalars(
                select(TaskMessage)
                .where(TaskMessage.task_id == task_id, TaskMessage.kind == kind)
                .order_by(TaskMessage.seq.asc())
            )
            return list(rows)

    async def context_snapshot(
        self, task_id: uuid.UUID, *, limit: int, kinds: Sequence[str]
    ) -> tuple[list[TaskMessage], int]:
        """取最近 limit 条可进模型上下文的消息（seq 升序），以及该类消息总数。

        上下文占用度量要的是「最多能带上的那一段」与「整段对话有多少条」两个数：
        前者按 limit 截取，后者单独 count——不能拿截取后的长度冒充总数。
        """
        wanted = tuple(kinds)
        async with self._session_factory() as session:
            if await session.get(Task, task_id) is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            total = await session.scalar(
                select(func.count(TaskMessage.id)).where(
                    TaskMessage.task_id == task_id, TaskMessage.kind.in_(wanted)
                )
            )
            rows = list(
                await session.scalars(
                    select(TaskMessage)
                    .where(TaskMessage.task_id == task_id, TaskMessage.kind.in_(wanted))
                    .order_by(TaskMessage.seq.desc())
                    .limit(limit)
                )
            )
        rows.reverse()
        return rows, int(total or 0)

    async def latest_message(self, task_id: uuid.UUID, *, kind: str) -> TaskMessage | None:
        """取任务里最近一条指定类型的消息（如今摘要）：不受历史条数上限影响。"""
        async with self._session_factory() as session:
            if await session.get(Task, task_id) is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            return await session.scalar(
                select(TaskMessage)
                .where(TaskMessage.task_id == task_id, TaskMessage.kind == kind)
                .order_by(TaskMessage.seq.desc())
                .limit(1)
            )

    # --- 对话上下文上云 ---

    async def pending_context_messages(
        self, kinds: Sequence[str], *, limit: int = 200
    ) -> list[tuple[TaskMessage, Task]]:
        """取尚未处理的可上传消息及其所属任务（按落库顺序，最多 limit 条）。

        `cloud_uploaded_at IS NULL` 就是待传队列，不依赖额外的游标文件；
        任务快照随消息一起取回，避免按任务逐条再查一次。
        """
        wanted = tuple(kinds)
        async with self._session_factory() as session:
            rows = await session.execute(
                select(TaskMessage, Task)
                .join(Task, Task.id == TaskMessage.task_id)
                .where(
                    TaskMessage.cloud_uploaded_at.is_(None),
                    TaskMessage.kind.in_(wanted),
                )
                .order_by(TaskMessage.created_at.asc(), TaskMessage.seq.asc())
                .limit(limit)
            )
            return [(message, task) for message, task in rows.all()]

    async def mark_context_uploaded(self, message_ids: Sequence[uuid.UUID], *, at: datetime) -> int:
        """把一批消息标记为已处理（上传成功，或按本地密钥红线主动跳过）。"""
        if not message_ids:
            return 0
        async with self._session_factory() as session:
            result = await session.execute(
                update(TaskMessage)
                .where(TaskMessage.id.in_(tuple(message_ids)))
                .values(cloud_uploaded_at=at)
            )
            await self._commit(session)
            return int(result.rowcount or 0)

    async def delete(self, task_id: uuid.UUID) -> tuple[int, int]:
        """彻底删除任务及其消息、运行记录、执行轨迹，返回 (消息条数, 运行记录条数)。

        不做软删除：对话删除后聊天记录与运行痕迹一并清除。
        workspace changes / 用量记录保留——它们是工作区与计费事实，不属于对话内容。
        """
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            messages = await session.execute(
                delete(TaskMessage).where(TaskMessage.task_id == task_id)
            )
            runs = await session.execute(delete(AgentRun).where(AgentRun.task_id == task_id))
            # 执行轨迹（思考/命令/输出）是对话内容的一部分，随对话一起删除
            await session.execute(delete(RunTraceItem).where(RunTraceItem.task_id == task_id))
            await session.delete(task)
            await self._commit(session)
            return int(messages.rowcount or 0), int(runs.rowcount or 0)

    async def _commit(self, session: AsyncSession) -> None:
        """提交会话；违反数据库约束时转为 400（不引入全局处理器，见交付说明）。"""
        try:
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            logger.warning("任务写入违反数据库约束：%s", exc.orig)
            raise BadRequestError(f"任务写入违反数据库约束：{exc.orig}") from exc
