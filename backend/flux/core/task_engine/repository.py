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

from sqlalchemy import and_, delete, func, or_, select, text, update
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
    ModelSource,
    PermissionMode,
    SelectionState,
    TaskMessageRole,
    TaskOrigin,
    TaskStatus,
    TurnState,
)
from flux.errors import BadRequestError, ConflictError, NotFoundError
from flux.logging import get_logger
from flux.models.agent_run import AgentRun
from flux.models.project import Project
from flux.models.run_trace import RunTraceItem
from flux.models.task import Task, TaskMessage, TaskTurn, TurnInferenceRef

logger = get_logger(__name__)

#: 切换模型时必须拒绝的任务状态：运行中与启动阶段都不允许改当前轮的付款方
_SELECTION_LOCKED_STATUSES = frozenset(
    {TaskStatus.RUNNING.value, TaskStatus.WAITING_FOR_USER_DECISION.value}
)


def _reset_selection(task: Task) -> None:
    """换 Agent 时清掉任务级模型覆盖。

    付费任务不能被静默改回原生配置（那等于换了一个付款方）：来源保留 `flux`，
    但状态标为需重选，用户必须重新确认商品与报价后才会再执行。
    """
    paid = task.model_source == ModelSource.FLUX.value
    task.model = None
    task.api_key_id = None
    task.offer_id = None
    task.price_version = None
    if paid:
        task.selection_state = SelectionState.NEEDS_RESELECTION.value
        return
    task.model_source = ModelSource.NATIVE.value
    task.selection_state = SelectionState.READY.value
    task.selection_revision = int(task.selection_revision or 0) + 1


def _selection_projection(task: Task) -> dict[str, Any]:
    """当前选择投影（冲突响应携带；不含任何密钥）。"""
    return {
        "model_source": task.model_source or ("byok" if task.api_key_id is not None else "native"),
        "model": task.model,
        "key_id": str(task.api_key_id) if task.api_key_id is not None else None,
        "offer_id": task.offer_id,
        "price_version": task.price_version,
        "selection_revision": task.selection_revision,
        "selection_state": task.selection_state or SelectionState.READY.value,
    }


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
        team_job_id: uuid.UUID | None = None,
        context_source_id: uuid.UUID | None = None,
        client_request_id: str | None = None,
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
                # 来源显式落库：有 key → byok，否则 native。历史空值由迁移回填，绝不推导成 flux。
                model_source=(
                    ModelSource.BYOK.value if api_key_id is not None else ModelSource.NATIVE.value
                ),
                selection_revision=1,
                selection_state=SelectionState.READY.value,
                origin=str(origin),
                bot_name=(bot_name or "").strip()[:64] or None,
                avatar_shape=avatar_shape,
                avatar_color=avatar_color,
                agent_capabilities=agent_capabilities,
                workspace_root=workspace_root,
                automation_id=automation_id,
                team_job_id=team_job_id,
                context_source_id=context_source_id,
                client_request_id=(client_request_id or "").strip()[:64] or None,
            )
            session.add(task)
            await self._commit(session)
            # created_at 由数据库 server_default 生成：离开会话前取回，响应体才能带上真实时间
            await session.refresh(task)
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
            lookup_id = (
                uuid.UUID(task_id).hex if isinstance(task_id, str) and "-" in task_id else task_id
            )
            task = await session.get(Task, lookup_id)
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
        statement = (
            select(Task)
            .where(Task.team_job_id.is_(None))
            .order_by(Task.created_at.desc(), Task.id.desc())
            .limit(limit)
        )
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
            .where(TaskMessage.kind.not_in(("team_report", "wake_event")))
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
            .where(Task.team_job_id.is_(None))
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

    async def set_team_mode(self, task_id: uuid.UUID, enabled: bool) -> Task:
        """打开 / 关闭本对话的团队模式（只影响后续 Run 是否允许 team.spawn）。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.team_mode = bool(enabled)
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
            _reset_selection(task)
            task.source_removed = False
            task.removed_source_id = None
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
            _reset_selection(task)
            task.source_removed = False
            task.removed_source_id = None
            await self._commit(session)
            return task, pending

    async def set_model(
        self,
        task_id: uuid.UUID,
        model: str | None,
        api_key_id: uuid.UUID | None = None,
    ) -> Task:
        """设置任务级模型选择；`api_key_id=None` 表示原生模型，`model=None` 表示回默认。

        用户重新选择模型 / 密钥即视为修复了「来源已移除」，同时清掉提示字段。
        """
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.model = (model or "").strip() or None
            task.api_key_id = api_key_id if task.model else None
            task.source_removed = False
            task.removed_source_id = None
            # 旧契约（model + key_id）只会产出 native / byok：付费来源必须先显式切换。
            task.model_source = (
                ModelSource.BYOK.value if task.api_key_id is not None else ModelSource.NATIVE.value
            )
            task.offer_id = None
            task.price_version = None
            task.selection_state = SelectionState.READY.value
            task.selection_revision = int(task.selection_revision or 0) + 1
            await self._commit(session)
            return task

    async def switch_selection(
        self,
        task_id: uuid.UUID,
        *,
        expected_selection_revision: int | None,
        model_source: str,
        model: str | None,
        api_key_id: uuid.UUID | None,
        offer_id: str | None,
        price_version: str | None,
    ) -> Task:
        """条件更新一次模型选择（内置模型实施单 §7.1 / §7.4）。

        同一事务内检查当前版本、执行状态与占用关系：

        - 运行中 / 启动阶段的切换一律拒绝（不能中途把本轮交给另一个付款方）；
        - `expected_selection_revision` 与库内版本不一致时 409 `selection_changed`，
          并返回当前版本供客户端刷新；
        - 切换必须显式清空另一来源的专用字段，不允许"旧价 + 新来源"混合。
        """
        async with self._session_factory() as session:
            await self._begin_write_transaction(session)
            task = await session.get(Task, task_id, with_for_update=True)
            if task is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            if task.status in _SELECTION_LOCKED_STATUSES:
                raise ConflictError(
                    "任务正在执行，本轮结束后再切换模型",
                    code="turn_busy",
                    details={"task_id": str(task_id), "status": task.status},
                )
            current = task.selection_revision
            if (
                expected_selection_revision is not None
                and current is not None
                and int(expected_selection_revision) != int(current)
            ):
                raise ConflictError(
                    "模型选择已被另一处修改，请刷新后重新确认",
                    code="selection_changed",
                    details={"current_selection": _selection_projection(task)},
                )
            task.model_source = model_source
            task.model = (model or "").strip() or None
            task.api_key_id = api_key_id
            task.offer_id = offer_id
            task.price_version = price_version
            task.selection_revision = int(current or 0) + 1
            task.selection_state = SelectionState.READY.value
            # 显式重选即解除「来源已移除」拦截（BE-03），与 set_model 保持一致。
            task.source_removed = False
            task.removed_source_id = None
            await self._commit(session)
            await session.refresh(task)
            return task

    async def mark_selection_invalid(self, task_id: uuid.UUID, state: SelectionState) -> Task:
        """把选择标为失效（Key 被删 / 停用、商品下架）：要求用户重选，绝不自动换来源。"""
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.selection_state = state.value
            await self._commit(session)
            return task

    async def list_stale_key_selections(self) -> list[Task]:
        """找出引用了不存在 Key 的任务（历史库升级后的巡检用）。"""
        from flux.models.api_key import ApiKey

        async with self._session_factory() as session:
            statement = (
                select(Task)
                .outerjoin(ApiKey, ApiKey.id == Task.api_key_id)
                .where(Task.api_key_id.is_not(None), ApiKey.id.is_(None))
            )
            return list(await session.scalars(statement))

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

    async def reopen(self, task_id: uuid.UUID) -> Task:
        """把终态对话重新打开：清掉上一轮 run_id、状态回到 pending。

        同一对话的后续消息靠它续跑；历史消息、确认卡与项目关联都保留。
        """
        async with self._session_factory() as session:
            task = await self._require(session, task_id)
            task.status = TaskStatus.PENDING.value
            task.run_id = None
            await self._commit(session)
            return task

    async def get_by_run_id(self, run_id: str) -> Task | None:
        """按 DSH Run 反查任务；没有对应任务时返回 None（Run 可以是独立发起的）。"""
        async with self._session_factory() as session:
            return await session.scalar(select(Task).where(Task.run_id == run_id))

    # --- 轮次（内置模型实施单 §5.3 / §7.4）---

    async def find_turn(
        self, *, account_scope: str, device_id: str, client_message_id: str
    ) -> TaskTurn | None:
        """按（账号域, 节点, 消息 ID）查已受理轮次：幂等重放的第一道查找。"""
        async with self._session_factory() as session:
            return await session.scalar(
                select(TaskTurn).where(
                    TaskTurn.account_scope == account_scope,
                    TaskTurn.device_id == device_id,
                    TaskTurn.client_message_id == client_message_id,
                )
            )

    async def get_turn(self, turn_id: uuid.UUID) -> TaskTurn:
        async with self._session_factory() as session:
            turn = await session.get(TaskTurn, turn_id)
            if turn is None:
                raise NotFoundError(f"轮次 {turn_id} 不存在", details={"turn_id": str(turn_id)})
            return turn

    async def latest_accepted(self, task_id: uuid.UUID) -> TaskTurn | None:
        """任务最近一条已受理轮次（执行与取消都以它为准）。"""
        async with self._session_factory() as session:
            return await session.scalar(
                select(TaskTurn)
                .where(
                    TaskTurn.task_id == task_id,
                    TaskTurn.state.in_(
                        (
                            TurnState.ACCEPTED.value,
                            TurnState.QUEUED.value,
                            TurnState.STARTING.value,
                            TurnState.RUNNING.value,
                        )
                    ),
                )
                .order_by(TaskTurn.created_at.desc())
                .limit(1)
            )

    async def latest_turn(self, task_id: uuid.UUID) -> TaskTurn | None:
        """任务最近一条轮次（不论状态；取消已出站轮次时用）。"""
        async with self._session_factory() as session:
            return await session.scalar(
                select(TaskTurn)
                .where(TaskTurn.task_id == task_id)
                .order_by(TaskTurn.created_at.desc())
                .limit(1)
            )

    async def list_turns(self, task_id: uuid.UUID, *, limit: int = 20) -> list[TaskTurn]:
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(TaskTurn)
                .where(TaskTurn.task_id == task_id)
                .order_by(TaskTurn.created_at.desc())
                .limit(limit)
            )
            return list(rows)

    async def attach_run(self, turn_id: uuid.UUID, run_id: str) -> TaskTurn:
        """把本轮绑定到 Run（只写一次；重试不得换成另一个 Run）。"""
        async with self._session_factory() as session:
            turn = await session.get(TaskTurn, turn_id)
            if turn is None:
                raise NotFoundError(f"轮次 {turn_id} 不存在", details={"turn_id": str(turn_id)})
            if turn.run_id and turn.run_id != run_id:
                raise ConflictError(
                    "该轮次已绑定另一个 Run，禁止换 Run 重试",
                    code="request_pending",
                    details={"turn_id": str(turn_id), "run_id": turn.run_id},
                )
            turn.run_id = run_id
            if turn.state in {TurnState.ACCEPTED.value, TurnState.QUEUED.value}:
                turn.state = TurnState.STARTING.value
            await self._commit(session)
            return turn

    async def set_turn_state(
        self, turn_id: uuid.UUID, state: TurnState, *, retry_state: str | None = None
    ) -> TaskTurn:
        async with self._session_factory() as session:
            turn = await session.get(TaskTurn, turn_id)
            if turn is None:
                raise NotFoundError(f"轮次 {turn_id} 不存在", details={"turn_id": str(turn_id)})
            turn.state = state.value
            if retry_state is not None:
                turn.retry_state = retry_state
            await self._commit(session)
            return turn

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
        """把某条决策点置为终态；返回任务与更新后的记录。

        决策点不存在时抛 NotFoundError；已处于终态（resolved / rejected / expired /
        auto_resolved）时抛 ConflictError——这里带状态前置条件（CAS）：两台设备同时回答
        同一个问题时，只有先落库的那次生效，后到的不会覆盖先到的选择。
        """
        async with self._session_factory() as session:
            task, record = await self._resolve_decision_locked(
                session,
                task_id,
                decision_id,
                status=status,
                chosen=chosen,
                note=note,
                resolved_at=resolved_at,
            )
            await self._commit(session)
            return task, record

    async def resolve_decision_and_resume(
        self,
        task_id: uuid.UUID,
        decision_id: str,
        *,
        status: DecisionStatus,
        chosen: str | None,
        note: str | None,
        resolved_at: str,
        resume_status: TaskStatus,
        message_factory: Callable[[dict[str, Any]], MessageDraft],
        resume_from: TaskStatus | None = None,
    ) -> tuple[Task, dict[str, Any], TaskMessage]:
        """决策写入 + 任务回到 running + 结果消息，在同一事务里完成。

        要么三件事都落库、要么都不落：两台设备并发回答同一个决策点时，落败的一方
        连消息都写不进去（决策状态 CAS 失败 → 整笔回滚，抛 ConflictError），
        不会出现"多出一条 decision_result、任务状态却被另一路改掉"的半状态。

        `message_factory` 用落库后的决策记录构造结果消息（消息 payload 里要带终态记录，
        而记录只有在 CAS 成功后才存在）。
        `resume_from` 非空时只在任务当前正处该状态才回 running（审批超时收尾用：
        用户已经手动推进过任务就不要把状态改回去）。
        """
        async with self._session_factory() as session:
            task, record = await self._resolve_decision_locked(
                session,
                task_id,
                decision_id,
                status=status,
                chosen=chosen,
                note=note,
                resolved_at=resolved_at,
            )
            if resume_from is None or task.status == resume_from.value:
                task.status = resume_status.value
            written, run_id = await self._add_messages_in_session(
                session, task_id, (message_factory(record),)
            )
            await self._commit(session)
            for item in written:
                await session.refresh(item)
        await self._ingest_messages(task_id, run_id, written)
        return task, record, written[0]

    async def _begin_write_transaction(self, session: AsyncSession) -> None:
        """SQLite 上提前取得写锁（BEGIN IMMEDIATE）；其它方言交给行锁。

        SQLite 的默认事务是 DEFERRED：读取不加锁、写入时才升级，两个并发事务会同时
        读到同一份 pending 记录，后提交的静默覆盖先提交的。BEGIN IMMEDIATE 在第一条
        语句前就拿写锁，让「读 → 判断 → 写」整段串行（PostgreSQL 用 FOR UPDATE）。
        """
        bind = session.get_bind()
        if bind is None or bind.dialect.name != "sqlite":
            return
        if session.in_transaction():
            # 调用方已经开过语句（事务已隐式开始）：此时不能再发 BEGIN。
            return
        await session.execute(text("BEGIN IMMEDIATE"))

    async def _resolve_decision_locked(
        self,
        session: AsyncSession,
        task_id: uuid.UUID,
        decision_id: str,
        *,
        status: DecisionStatus,
        chosen: str | None,
        note: str | None,
        resolved_at: str,
    ) -> tuple[Task, dict[str, Any]]:
        """在调用方的事务里读改写决策点，不做提交。

        `decisions` 是 JSON 列，没有可以放进 WHERE 的「该记录是否仍是 pending」表达式，
        所以 CAS 只能落在「读取 → 判断 → 写入」这一段，必须保证这段不被并发穿插：

        - PostgreSQL：`SELECT ... FOR UPDATE` 锁住任务行，同一任务的并发决策串行化；
        - SQLite：延迟写锁要等到 flush 才拿，两个事务会同时读到 pending。这里用
          `BEGIN IMMEDIATE` 在读取前就取得写锁，第二个事务阻塞到第一个提交后重读，
          才看得到「已 resolved」并拒绝。
        """
        await self._begin_write_transaction(session)
        task = await session.get(Task, task_id, with_for_update=True)
        if task is None:
            raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
        records = list(task.decisions or [])
        for index, record in enumerate(records):
            if not isinstance(record, dict) or record.get("id") != decision_id:
                continue
            current = str(record.get("status") or "")
            if current != DecisionStatus.PENDING.value:
                raise ConflictError(
                    f"决策点 {decision_id} 已处理（当前状态：{current}）",
                    details={
                        "reason": "decision_already_resolved",
                        "task_id": str(task_id),
                        "decision_id": decision_id,
                        "current_status": current,
                        "current": record,
                    },
                )
            updated = {
                **record,
                "status": str(status),
                "chosen": chosen,
                "note": (note or "").strip() or None,
                "resolved_at": resolved_at,
            }
            records[index] = updated
            task.decisions = records
            await session.flush()
            return task, updated
        raise NotFoundError(
            f"决策点 {decision_id} 不存在",
            details={"task_id": str(task_id), "decision_id": decision_id},
        )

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
                from flux.core.task_engine.delegations import assignment

                session.add(delegated_task)
                await session.flush()
                session.add(
                    assignment(
                        task_id,
                        delegated_task.id,
                        delegated_task.id,
                        delegated_task.description,
                        initial=True,
                    )
                )
            await self._commit(session)
            if delegated_task is not None:
                await session.refresh(delegated_task)
            for message in created:
                # 同 create()：created_at 来自 server_default，离开会话前取回
                await session.refresh(message)
        await self._ingest_messages(task_id, run_id, created)
        return created

    async def _add_messages_in_session(
        self,
        session: AsyncSession,
        task_id: uuid.UUID,
        drafts: Sequence[MessageDraft],
    ) -> tuple[list[TaskMessage], str | None]:
        """在调用方的事务里追加消息，不做提交（供"决策 + 消息"同事务落库复用）。

        seq 由本方法在同一事务里分配；返回落库的消息与任务当前 run_id。
        """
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
        await session.flush()
        return created, run_id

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
        self,
        task_id: uuid.UUID,
        *,
        limit: int = 30,
        before: int | None = None,
        visible_only: bool = False,
    ) -> tuple[list[TaskMessage], bool]:
        """按 seq 升序返回一段消息，以及"是否还有更早的消息"。

        `before` 是向上懒加载的游标：只取 seq < before 的消息。
        默认取最新的一段——先按 seq 倒序多取一条判 has_more，再翻回升序给调用方。
        """
        async with self._session_factory() as session:
            if await session.get(Task, task_id) is None:
                raise NotFoundError(f"任务 {task_id} 不存在", details={"task_id": str(task_id)})
            statement = select(TaskMessage).where(TaskMessage.task_id == task_id)
            if visible_only:
                statement = statement.where(TaskMessage.kind.not_in(("team_report", "wake_event")))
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
        self,
        task_id: uuid.UUID,
        terms: Sequence[str],
        kinds: Sequence[str],
        *,
        limit: int = 2,
        earliest: bool = False,
    ) -> list[TaskMessage]:
        if not terms and not earliest:
            return []
        statement = select(TaskMessage).where(
            TaskMessage.task_id == task_id, TaskMessage.kind.in_(kinds)
        )
        if terms:
            statement = statement.where(
                or_(*(TaskMessage.content.icontains(term, autoescape=True) for term in terms))
            )
        statement = statement.order_by(
            TaskMessage.seq.asc() if earliest else TaskMessage.seq.desc()
        ).limit(limit)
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
            # 轮次与推理关联：授权引用与逻辑请求号属于对话内容，一并清除
            turn_ids = list(
                await session.scalars(select(TaskTurn.id).where(TaskTurn.task_id == task_id))
            )
            if turn_ids:
                await session.execute(
                    delete(TurnInferenceRef).where(TurnInferenceRef.turn_id.in_(tuple(turn_ids)))
                )
            await session.execute(delete(TaskTurn).where(TaskTurn.task_id == task_id))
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
