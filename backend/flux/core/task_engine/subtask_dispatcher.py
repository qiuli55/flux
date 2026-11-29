"""临时子任务调度（服务端权威）。

主助理不干活：用户提出执行需求时，由这里立即创建一条子任务（真实 Task），
把父对话当下的 agent / model / api_key_id 快照过去，在主对话写一张可点开的卡片，
然后在**后台**启动子任务的 Agent。父请求绝不等待子任务跑完。

子任务终态（完成/失败/取消）会回写一条父对话消息并推父对话 SSE——结果不能只烂在子任务里。
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from typing import Any

from flux.core.agent_runtime.runtimes.service import TaskStartAborted
from flux.core.context.projection import (
    redact_text,
    redacted_message,
    task_projection,
)
from flux.core.task_engine.cancellation import (
    TERMINAL_STATUSES,
    StopOutcome,
    children_needing_stop,
    stop_task,
)
from flux.core.task_engine.repository import MessageDraft
from flux.enums import TaskMessageRole, TaskOrigin, TaskStatus
from flux.errors import (
    AIOSError,
    ConfigurationError,
    ConflictError,
    NotFoundError,
)
from flux.logging import get_logger
from flux.models.task import Task

logger = get_logger(__name__)

#: 电脑 / runtime 不可用时给用户的中文说明（子任务与父对话都要说清）。
UNAVAILABLE_MESSAGE = "电脑现在不可用，这件事暂时办不了；等电脑回来我再继续，你先跟我聊别的。"

#: 同一父对话下同时进行中的子任务上限（保守常量，不做复杂配额）。
#: 超过时拒绝再派：Agent 太多会抢同一工作区，用户也难以逐个看住进度。
MAX_ACTIVE_SUBTASKS = 10

#: 这些异常 / 文案说明问题出在电脑或 runtime 本身，而不是这一次需求。
_UNAVAILABLE_ERRORS = (ConflictError, ConfigurationError, ConnectionError, TimeoutError)
_UNAVAILABLE_HINTS = (
    "runtime unavailable",
    "runtime 不可用",
    "电脑",
    "未接入",
    "not ready",
    "connection refused",
    "无法连接",
    "连接失败",
)


def _start_failure_text(exc: Exception) -> str:
    """把启动失败翻成一句用户能看懂的话，且不泄露内部堆栈。

    电脑 / runtime 不可用仍用 ``UNAVAILABLE_MESSAGE``；其它失败（例如模型通道拒绝、
    参数不合法）给出简短原因——我们自己抛的 ``AIOSError`` 文案本来就是写给用户看的，
    可以截短后展示；未知异常只给通用说明，完整 ``str(exc)`` 只留在 warning 日志里。
    """
    message = str(exc).strip()
    if isinstance(exc, _UNAVAILABLE_ERRORS) or any(
        hint in message.lower() for hint in _UNAVAILABLE_HINTS
    ):
        return UNAVAILABLE_MESSAGE
    if isinstance(exc, AIOSError) and message:
        return f"这件事没能启动：{message[:160]}"
    return "这件事没能启动，执行环境出了点问题；稍后可以再试一次。"


def status_label(status: str) -> str:
    return {
        TaskStatus.PENDING.value: "已派出",
        TaskStatus.RUNNING.value: "进行中",
        TaskStatus.WAITING_FOR_USER_DECISION.value: "等你决定",
        TaskStatus.COMPLETED.value: "已完成",
        TaskStatus.FAILED.value: "失败",
        TaskStatus.CANCELLED.value: "已取消",
    }.get(status, status)


def subtask_payload(task: Task, *, result: str | None = None, source: Any = None) -> dict[str, Any]:
    """卡片 / 结果消息的统一 payload：客户端据此渲染状态与跳转入口。

    ``title`` 会随 POST /messages、POST /start、GET /subtasks 三个 HTTP 出口下发，
    也可能作为子任务消息 payload 落库。这里统一按来源字面量**先打码再截断**：
    反序会把跨边界的密钥切成残片留在标题里。``source`` 传 Container / Settings
    （见 ``flux.core.context.projection.projection_literals``）。
    """
    title = (task.bot_name or task.description or "临时子任务").strip()
    if source is not None:
        title = redact_text(source, title)
    payload: dict[str, Any] = {
        "subtask_id": str(task.id),
        "parent_task_id": str(task.parent_task_id) if task.parent_task_id else None,
        "status": task.status,
        "status_label": status_label(task.status),
        "agent_id": str(task.agent_id) if task.agent_id else None,
        # 用 model_name 而不是 model：助手回复的 payload.model 是对象，
        # 同一 kind 命名空间里复用一个键会让三端解析歧义。
        "model_name": task.model,
        "api_key_id": str(task.api_key_id) if task.api_key_id else None,
        "title": title[:120],
    }
    if result is not None:
        payload["result"] = (redact_text(source, result) if source is not None else result)[:2000]
    return payload


class SubtaskDispatcher:
    """创建 / 更换 / 并行新增子任务，并在后台启动它们。"""

    def __init__(self, container: Any) -> None:
        self._container = container
        #: 后台启动协程的强引用，避免 create_task 后被 GC 回收
        self._jobs: set[asyncio.Task[Any]] = set()

    # --- 对外动作 ---

    async def dispatch(
        self,
        parent: Task,
        text: str,
        *,
        agent_id: uuid.UUID | None = None,
        model: str | None = None,
        api_key_id: uuid.UUID | None = None,
        replace: bool = False,
        note: str | None = None,
    ) -> tuple[Task, list[Any]]:
        """派一个子任务，返回 (子任务, 父对话新增消息)。父请求不等待执行。"""
        container = self._container
        cancelled: list[Task] = []
        if replace:
            cancelled = await self.cancel_active(parent)
        # 同一父对话的并发子任务设保守上限：超过时明确拒绝，不静默排队/无限并行。
        # 更换会先停掉最近一个，净数量不变，因此按停止后的活跃数判断。
        active = await children_needing_stop(container, parent.id)
        if len(active) >= MAX_ACTIVE_SUBTASKS:
            raise ConflictError(
                f"同时进行的子任务已达 {MAX_ACTIVE_SUBTASKS} 个上限；"
                "先等其中一些结束或停掉几个，再派新的",
                details={
                    "parent_task_id": str(parent.id),
                    "active_subtasks": len(active),
                    "limit": MAX_ACTIVE_SUBTASKS,
                },
            )
        # 更换是「接着做同一需求」：新子任务沿用被替换任务的原始需求，
        # 而不是把「换用某某做」这句指令本身当成需求。
        requirement = text.strip()
        if replace and cancelled:
            requirement = (cancelled[-1].description or requirement).strip()

        # 子任务标题同样是用户可见文案：先按配置清单打码再截断，避免截断留下密钥残片。
        bot_name = redact_text(container, requirement or "临时子任务")[:40]
        child = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description=requirement or (parent.description or "临时子任务"),
            priority=parent.priority,
            project_id=parent.project_id,
            # 默认快照父对话当下的选择；用户明确指定时才覆盖
            agent_id=agent_id if agent_id is not None else parent.agent_id,
            decision_mode=parent.decision_mode,
            permission_mode=parent.permission_mode,
            model=model if model is not None else parent.model,
            api_key_id=api_key_id if api_key_id is not None else parent.api_key_id,
            origin=TaskOrigin.SUBTASK,
            bot_name=bot_name,
            parent_task_id=parent.id,
        )

        if note is None and replace:
            label = self._selection_label(
                agent_id if agent_id is not None else parent.agent_id,
                model if model is not None else parent.model,
            )
            note = f"已按你的要求更换为 {label}，原任务已停止，新任务已派出。"
        headline = note or "已交给子任务处理，你可以继续跟我说。"
        drafts = [
            MessageDraft(
                role=TaskMessageRole.ASSISTANT.value,
                kind="subtask",
                content=headline,
                payload=subtask_payload(child, source=container),
            )
        ]
        for old in cancelled:
            drafts.append(
                MessageDraft(
                    role=TaskMessageRole.ASSISTANT.value,
                    kind="subtask_result",
                    content=f"已停止上一个子任务（{status_label(old.status)}）。",
                    payload=subtask_payload(old, result="已被更换", source=container),
                )
            )
        messages = await container.task_repo.add_messages(parent.id, drafts)
        await container.task_stream.publish(
            parent.id,
            "subtask_created",
            {
                "message": redacted_message(container, messages[0]),
                "subtask": task_projection(container, child),
                "replaced": [str(item.id) for item in cancelled],
            },
        )
        for old in cancelled:
            await container.task_stream.publish(
                parent.id,
                "subtask_updated",
                {"subtask_id": str(old.id), "status": old.status},
            )

        # 后台启动：父请求在这里就返回，绝不 await 子任务跑完
        job = asyncio.create_task(self._start_child(child.id))
        self._jobs.add(job)
        job.add_done_callback(self._jobs.discard)
        logger.info(
            "已派子任务 parent=%s child=%s replace=%s agent=%s model=%s",
            parent.id,
            child.id,
            replace,
            child.agent_id,
            child.model,
        )
        return child, messages

    async def cancel_active(self, parent: Task) -> list[Task]:
        """停止「最近一个进行中的」子任务（更换时用），返回被停止的任务。

        用户可能同时开了多个并行子任务；没说指定哪一个时，按产品决定只更换最近一个，
        其余并行任务继续跑。

        取消走与 ``cancel_task`` 相同的语义（见 ``cancellation.stop_task``）：取消失败
        时绝不假装已取消。清理失败会抛 ``ConflictError``，调用方（``dispatch``）因此
        不会派出新子任务——避免旧 Agent 仍在改工作区时又起一个。
        """
        container = self._container
        # 除了未终态子任务，还要带上「停止失败、run 可能仍活着」的：那类任务状态是
        # failed，但绝不能当成已安全终结而跳过补停。
        active = await children_needing_stop(container, parent.id)
        if not active:
            return []
        child = active[-1]
        outcome = await stop_task(container, child)
        if not outcome.is_safe:
            raise ConflictError(
                "原来的子任务没能停下来，仍可能有 Agent 在改工作区；先不要派新的子任务",
                details={"parent_task_id": str(parent.id), "subtask_id": str(child.id)},
            )
        updated = await container.task_repo.get(child.id)
        content = (
            "子任务在更换前已经完成。"
            if outcome is StopOutcome.COMPLETED
            else "子任务已被更换，本轮停止。"
        )
        await container.task_repo.add_messages(
            child.id,
            [
                MessageDraft(
                    role=TaskMessageRole.ASSISTANT.value,
                    kind="run_finished",
                    content=content,
                    payload={"status": str(updated.status), "reason": "replaced"},
                )
            ],
        )
        return [updated]

    def _selection_label(self, agent_id: uuid.UUID | None, model: str | None) -> str:
        """给用户看的选择说明：Agent 名（认不出时用 id 前缀）+ 模型。"""
        parts: list[str] = []
        if agent_id is not None:
            try:
                parts.append(str(self._container.agents.get(str(agent_id)).spec.name))
            except Exception:  # noqa: BLE001 - 注册表里没有就退回 id 前缀，不阻塞调度
                parts.append(f"Agent {str(agent_id)[:8]}")
        else:
            parts.append("内置执行器")
        if model:
            parts.append(f"模型 {model}")
        return " · ".join(parts)

    # --- 后台启动 ---

    async def _start_child(self, child_id: uuid.UUID) -> None:
        container = self._container
        try:
            child = await container.task_repo.get(child_id)
            # 派出后、后台真正启动前可能已被「更换」取消：终态子任务不能再起 Run
            if child.status in TERMINAL_STATUSES:
                return
            result = await container.task_run_service.start(child)
            # start() 返回的 run_id 是补停的唯一抓手：即使任务行已被删掉，
            # 也还能用它对上刚拉起的 Run。
            run_id = _run_id_of(result)
            # 竞态窗口：start() 期间 / 返回前，子任务可能已被取消、结束或删库。
            # 再取一次，若已是终态就按统一取消语义停掉刚刚拉起的 Run——不能让它
            # 继续改工作区，也不能把已完成 / 已取消的结果覆盖成别的状态。
            try:
                latest = await container.task_repo.get(child_id)
            except NotFoundError:
                # 启动窗口内被级联删库：行没了，但 Run 可能已经拉起，必须补停。
                await _stop_orphan_run(container, run_id, child_id)
                return
            # 没有 run_id 的终态说明根本没有 Run 可停：保留原终态，别把 failed /
            # completed 覆盖成 cancelled。
            if latest.status in TERMINAL_STATUSES and latest.run_id:
                try:
                    await stop_task(container, latest)
                except Exception:  # noqa: BLE001 - 收尾失败要留痕，不能静默
                    logger.exception("子任务启动竞态收尾失败 child=%s", child_id)
        except TaskStartAborted:
            # start() 在预登记 / 拉起后复查时发现任务已终态或已不存在：它已自行
            # 收尾（或根本没拉起），保持原终态，绝不能走 _fail_to_start 改成 failed。
            return
        except Exception as exc:  # noqa: BLE001 - 起不来要如实失败，不能让父对话一直等
            await self._fail_to_start(child_id, exc)

    async def _fail_to_start(self, child_id: uuid.UUID, exc: Exception) -> None:
        container = self._container
        try:
            child = await container.task_repo.get(child_id)
        except NotFoundError:
            return
        if child.status in TERMINAL_STATUSES:
            # 用户已经更换/停掉/删掉它：不要用「启动失败」覆盖任何终态。
            return
        # 完整内部异常只进 warning 日志；用户可见文案走 _start_failure_text 的收敛版本，
        # 不把堆栈、内部路径等原始异常直接写进消息 payload（GET 消息会原样读回）。
        reason = str(exc)
        text = _start_failure_text(exc)
        logger.warning("子任务启动失败 child=%s error=%s", child_id, reason)
        with contextlib.suppress(Exception):
            child = await container.task_repo.set_status(child_id, TaskStatus.FAILED)
        with contextlib.suppress(Exception):
            await container.task_repo.add_messages(
                child.id,
                [
                    MessageDraft(
                        role=TaskMessageRole.ASSISTANT.value,
                        kind="run_finished",
                        content=text,
                        payload={
                            "status": str(TaskStatus.FAILED),
                            # 只放用户可见的收敛文案；原始异常在 warning 日志里。
                            "error": text,
                            "unavailable": text == UNAVAILABLE_MESSAGE,
                        },
                    )
                ],
            )
            await container.task_stream.publish(
                child.id,
                "run_finished",
                {"status": str(TaskStatus.FAILED), "message": text},
            )
        # 父对话回写与子任务消息用同一句话，用户在哪边看到的解释都一致。
        await self.on_child_terminal(child, TaskStatus.FAILED, text)

    # --- 终态回写父对话 ---

    async def on_child_terminal(self, child: Task, status: TaskStatus, result: str) -> None:
        """子任务结束时在父对话写一句简短结果，并推父对话 SSE。"""
        if child.parent_task_id is None:
            return
        container = self._container
        try:
            parent = await container.task_repo.get(child.parent_task_id)
        except NotFoundError:
            return
        text = _terminal_text(status, result)
        payload = subtask_payload(child, result=text, source=container)
        payload["status"] = str(status)
        payload["status_label"] = status_label(str(status))
        message = (
            await container.task_repo.add_messages(
                parent.id,
                [
                    MessageDraft(
                        role=TaskMessageRole.ASSISTANT.value,
                        kind="subtask_result",
                        content=text,
                        payload=payload,
                    )
                ],
            )
        )[0]
        await container.task_stream.publish(
            parent.id,
            "subtask_updated",
            {
                "subtask_id": str(child.id),
                "status": str(status),
                "message": redacted_message(container, message),
            },
        )
        logger.info(
            "子任务终态已回写父对话 parent=%s child=%s status=%s", parent.id, child.id, status
        )


def _run_id_of(result: Any) -> str:
    """从 `start()` 的返回值取本次 run_id（测试替身可能只回一个空对象）。"""
    run_id = str(getattr(result, "run_id", "") or "")
    if run_id:
        return run_id
    task = getattr(result, "task", None)
    return str(getattr(task, "run_id", "") or "")


async def _stop_orphan_run(container: Any, run_id: str, child_id: uuid.UUID) -> None:
    """任务行已被删除时，用 run_id 补停已经拉起的 Run 并解绑流映射。

    行都没了，不能走 ``stop_task``（那要读写任务状态）；这里直接停 Run。
    失败如实记日志，不假装已经停干净。
    """
    if not run_id:
        logger.warning("子任务已删除但缺少 run_id，无法补停 child=%s", child_id)
        return
    container.task_stream.unbind_run(run_id)
    try:
        await container.dsh.cancel(run_id)
    except NotFoundError:
        # Run 已不存在：目的（不再有 Agent 改工作区）已经达到。
        return
    except Exception:  # noqa: BLE001 - 清理失败要留痕，不能静默
        logger.exception("子任务已删除，补停 Run 失败 child=%s run=%s", child_id, run_id)


def _terminal_text(status: TaskStatus, result: str) -> str:
    body = (result or "").strip()
    if status is TaskStatus.COMPLETED:
        return f"子任务完成：{body[:600]}" if body else "子任务已完成，点开可以看过程。"
    if status is TaskStatus.CANCELLED:
        return f"子任务已取消：{body[:300]}" if body else "子任务已取消。"
    return f"子任务失败：{body[:400]}" if body else UNAVAILABLE_MESSAGE


__all__ = [
    "MAX_ACTIVE_SUBTASKS",
    "SubtaskDispatcher",
    "UNAVAILABLE_MESSAGE",
    "status_label",
    "subtask_payload",
]
