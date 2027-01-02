"""自动化服务（R6）：校验、创建独立会话、运行历史与启动对账。

每次运行都是**新的独立会话**：新建 task、不复制上一次对话上下文、不沿用旧 task_id；
权限用该自动化保存的模式，且运行中不允许通过 ``/permission-mode`` 升到更高模式。
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.core.agent_capabilities import (
    AgentCapabilityService,
    ensure_automation_creation_allowed,
    permission_rank,
)
from flux.core.agent_runtime.manager import AGENT_KIND_LOCAL, AgentSpec
from flux.core.agent_runtime.repository import AgentRepository
from flux.core.agent_runtime.runtimes.base import DEFAULT_RUNTIME, KNOWN_RUNTIMES
from flux.core.automations.repository import AutomationRepository
from flux.core.automations.scheduler import (
    compute_next_run,
    local_timezone_name,
    normalize_schedule,
    parse_timezone,
)
from flux.core.permissions.capabilities import ensure_permission_mode_supported
from flux.core.permissions.modes import MODE_LABELS, normalize_mode
from flux.core.task_engine.repository import TaskRepository
from flux.enums import (
    AgentRole,
    AutomationRunStatus,
    AutomationTrigger,
    Capability,
    DecisionMode,
    PermissionMode,
    TaskOrigin,
    TaskStatus,
)
from flux.errors import ValidationError
from flux.logging import get_logger
from flux.models.automation import Automation, AutomationRun
from flux.models.task import Task

logger = get_logger(__name__)

#: 创建自动化运行任务时给 Agent 的默认能力（平台执行的 Agent 需要能读写与跑命令）。
_AUTOMATION_AGENT_PERMISSIONS = (
    Capability.FILE_READ,
    Capability.FILE_WRITE,
    Capability.TERMINAL_EXECUTE,
)

#: 运行状态映射：任务终态 → 自动化历史状态。
_TASK_STATUS_TO_RUN = {
    TaskStatus.COMPLETED.value: AutomationRunStatus.SUCCEEDED.value,
    TaskStatus.FAILED.value: AutomationRunStatus.FAILED.value,
    TaskStatus.CANCELLED.value: AutomationRunStatus.CANCELLED.value,
}

_SKIPPED_BACKEND_OFFLINE = "后端不在线，未执行"
_SKIPPED_PREVIOUS_RUNNING = "上一轮仍在运行，本轮跳过"
#: 取消后台执行时给用户看的原因（与用户主动「取消任务」的 CANCELLED 有意区分）。
_CANCELLED_REASON = "已取消"
#: 服务关闭后拒绝再启动新运行。
_SERVICE_CLOSED_REASON = "自动化服务已关闭，无法启动新的运行"
#: 进程重启后残留的 running 历史：上一轮后台任务已随进程消失，不是本轮取消。
_STALE_RUNNING_REASON = "服务重启中断"
#: aclose 等待后台任务退出的上限（秒）：超时允许返回，不能拖死 dispose。
ACLOSE_TIMEOUT_SECONDS = 5.0


class AutomationService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        agents: Any,
        task_repo: TaskRepository,
        capabilities: AgentCapabilityService,
        run_repository: Any,
        run_task: Callable[[Task], Awaitable[Any]] | None = None,
        agent_repository: AgentRepository | None = None,
        container: Any = None,
    ) -> None:
        self._session_factory = session_factory
        self._agents = agents
        self._tasks = task_repo
        self._capabilities = capabilities
        self._runs = run_repository
        self._agent_repository = agent_repository
        self._container = container
        self._repository = AutomationRepository(session_factory)
        #: 可注入的执行器：默认走 TaskRunService.start；测试可替换为 fake，避免真拉起 CLI。
        self.run_task = run_task or self._default_run_task
        self._background: set[asyncio.Task[Any]] = set()
        #: aclose 一开始就置位：关闭后不再启动新的后台执行任务。
        self._closed = False

    @property
    def repository(self) -> AutomationRepository:
        return self._repository

    # --- 列表 / 创建 / 编辑 / 删除 ---

    async def list(self) -> list[dict[str, Any]]:
        rows = await self._repository.list()
        latest = await self._repository.latest_runs([row.id for row in rows])
        return [row.to_dict(latest_run=latest.get(str(row.id))) for row in rows]

    async def get(self, automation_id: str) -> Automation:
        return await self._repository.get(automation_id)

    async def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        agent = self._require_agent(payload.get("agent"))
        trigger = self._require_trigger(payload.get("trigger"))
        permission_mode = normalize_mode(
            payload.get("permission_mode") or PermissionMode.NORMAL.value
        )
        ensure_permission_mode_supported(agent, permission_mode, action="setting")
        schedule = normalize_schedule(payload.get("schedule"))
        if trigger == AutomationTrigger.SCHEDULED.value and schedule is None:
            raise ValidationError("定时自动化必须给出 schedule", details={"field": "schedule"})
        if trigger == AutomationTrigger.MANUAL.value:
            schedule = None
        timezone_name = str(payload.get("timezone") or "").strip() or local_timezone_name()
        parse_timezone(timezone_name)
        working_directory = self._working_directory(payload.get("working_directory"))
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValidationError("自动化名称不能为空", details={"field": "name"})
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValidationError("提示词不能为空", details={"field": "prompt"})
        source = str(payload.get("source") or "user").strip() or "user"
        created_by_agent = str(payload.get("created_by_agent") or "").strip() or None
        if source == "agent" or created_by_agent:
            # R5：Agent 来源创建自动化必须打开「创建定时任务」；用户手动新建不受限制。
            # 同时接受 source=agent 与显式 created_by_agent 两种来源标记。
            owner = created_by_agent or agent
            snapshot = await self._capabilities.snapshot_for(owner)
            ensure_automation_creation_allowed(snapshot)
            created_by_agent = owner
        enabled = bool(payload.get("enabled", True))
        next_run = (
            compute_next_run(schedule, timezone_name)
            if trigger == AutomationTrigger.SCHEDULED.value
            else None
        )
        row = await self._repository.create(
            name=name,
            agent=agent,
            prompt=prompt,
            working_directory=working_directory,
            trigger=trigger,
            enabled=enabled,
            schedule=schedule,
            timezone=timezone_name,
            permission_mode=permission_mode,
            source=source,
            created_by_agent=created_by_agent,
            next_run_at=next_run,
        )
        return row.to_dict(latest_run=None)

    async def update(self, automation_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        row = await self._repository.get(automation_id)
        fields: dict[str, Any] = {}
        if "name" in payload:
            name = str(payload.get("name") or "").strip()
            if not name:
                raise ValidationError("自动化名称不能为空", details={"field": "name"})
            fields["name"] = name
        if "prompt" in payload:
            prompt = str(payload.get("prompt") or "").strip()
            if not prompt:
                raise ValidationError("提示词不能为空", details={"field": "prompt"})
            fields["prompt"] = prompt
        if "working_directory" in payload:
            fields["working_directory"] = self._working_directory(payload.get("working_directory"))
        agent = row.agent
        if "agent" in payload:
            agent = self._require_agent(payload.get("agent"))
            fields["agent"] = agent
        if "permission_mode" in payload:
            mode = normalize_mode(payload.get("permission_mode"))
            ensure_permission_mode_supported(agent, mode, action="setting")
            fields["permission_mode"] = mode
        trigger = row.trigger
        if "trigger" in payload:
            trigger = self._require_trigger(payload.get("trigger"))
            fields["trigger"] = trigger
        schedule = row.schedule
        if "schedule" in payload:
            schedule = normalize_schedule(payload.get("schedule"))
        if trigger == AutomationTrigger.MANUAL.value:
            schedule = None
        elif schedule is None:
            raise ValidationError("定时自动化必须给出 schedule", details={"field": "schedule"})
        fields["schedule"] = schedule
        if "enabled" in payload:
            fields["enabled"] = bool(payload.get("enabled"))
        elif row.enabled is False and trigger == AutomationTrigger.SCHEDULED.value:
            fields["enabled"] = False
        # 改 schedule / trigger 时重算；时区保持创建时的值，不被请求时区覆盖。
        fields["next_run_at"] = (
            compute_next_run(schedule, row.timezone)
            if trigger == AutomationTrigger.SCHEDULED.value
            else None
        )
        updated = await self._repository.update(automation_id, **fields)
        latest = await self._repository.latest_run(automation_id)
        return updated.to_dict(latest_run=latest)

    async def delete(self, automation_id: str) -> dict[str, Any]:
        row = await self._repository.soft_delete(automation_id)
        return {**row.to_dict(latest_run=None), "deleted": True}

    async def runs(self, automation_id: str) -> list[dict[str, Any]]:
        # 软删后仍可按 id 查历史：先确认记录存在（含软删），再列 runs。
        await self._repository.get(automation_id, include_deleted=True)
        return [row.to_dict() for row in await self._repository.list_runs(automation_id)]

    # --- 运行 ---

    async def run_now(self, automation_id: str, *, trigger: str = "manual") -> dict[str, Any]:
        row = await self._repository.get(automation_id)
        return await self._start(row, trigger=trigger)

    async def run_due(self) -> int:
        """调度器 tick：处理所有到期且启用的自动化；返回处理条数。"""
        now = datetime.now(timezone.utc)
        due = await self._repository.due(now)
        handled = 0
        for row in due:
            try:
                await self._start(row, trigger="scheduled")
            except Exception as exc:  # noqa: BLE001 - 单条失败不阻塞其他自动化
                message = getattr(exc, "message", None) or str(exc) or "自动化启动失败"
                await self._repository.create_run(
                    automation_id=row.id,
                    status=AutomationRunStatus.FAILED.value,
                    reason=message,
                    trigger="scheduled",
                    finished_at=datetime.now(timezone.utc),
                )
                logger.warning("automation.tick.failed automation=%s error=%s", row.id, message)
            finally:
                next_run = compute_next_run(
                    row.schedule, row.timezone, now=datetime.now(timezone.utc)
                )
                await self._repository.update(row.id, next_run_at=next_run)
                handled += 1
        return handled

    async def reconcile_missed(self) -> int:
        """启动对账：过期 next_run 不补跑每一拍，只记一条跳过并移到未来周期。

        同时把进程重启后残留的 ``running`` 执行历史收口为失败（原因「服务重启中断」）：
        上一轮后台任务已随进程消失，不会有终态事件来收敛；不收口的话下一条 `_start`
        会一直按「上一轮仍在运行」跳过。
        """
        now = datetime.now(timezone.utc)
        stale = await self._repository.overdue(now)
        for row in stale:
            await self._repository.create_run(
                automation_id=row.id,
                status=AutomationRunStatus.SKIPPED.value,
                reason=_SKIPPED_BACKEND_OFFLINE,
                trigger="scheduled",
                started_at=now,
                finished_at=now,
            )
            next_run = compute_next_run(row.schedule, row.timezone, now=now)
            await self._repository.update(row.id, next_run_at=next_run)
            logger.info(
                "automation.missed automation=%s reason=%s", row.id, _SKIPPED_BACKEND_OFFLINE
            )
        for run in await self._repository.list_running():
            await self._repository.update_run(
                run.id,
                status=AutomationRunStatus.FAILED.value,
                finished_at=datetime.now(timezone.utc),
                reason=_STALE_RUNNING_REASON,
            )
            if run.task_id is not None:
                try:
                    await self._mark_task_failed_if_active(run.task_id)
                except Exception:  # noqa: BLE001 - 单条任务收尾失败不阻塞其它对账
                    logger.warning(
                        "automation.reconcile.task_failed automation=%s task=%s",
                        run.automation_id,
                        run.task_id,
                        exc_info=True,
                    )
            logger.info(
                "automation.stale_running automation=%s run=%s reason=%s",
                run.automation_id,
                run.id,
                _STALE_RUNNING_REASON,
            )
        return len(stale)

    async def record_task_terminal(self, run_id: str) -> None:
        """任务 Run 落终态后，把对应自动化历史从 running 收敛到终态。"""
        try:
            run = await self._runs.get(run_id)
            if run is None or run.task_id is None:
                return
            task = await self._tasks.get(run.task_id)
            history = await self._repository.run_for_task(run.task_id)
            if history is None or history.status != AutomationRunStatus.RUNNING.value:
                return
            status = _TASK_STATUS_TO_RUN.get(task.status)
            if status is None:
                return
            await self._repository.update_run(
                history.id,
                status=status,
                finished_at=datetime.now(timezone.utc),
                reason=None if status == AutomationRunStatus.SUCCEEDED.value else task.result,
            )
        except Exception:  # noqa: BLE001 - 历史收敛失败不能影响任务收尾
            logger.warning("自动运行历史收敛失败 run=%s", run_id, exc_info=True)

    async def drain(self) -> None:
        """等待所有后台执行收尾（仅供测试 / 退出时使用）。"""
        pending = [task for task in self._background if not task.done()]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def aclose(self, timeout: float = ACLOSE_TIMEOUT_SECONDS) -> None:
        """服务关闭：取消并等待自己起的后台执行任务，最多等 ``timeout`` 秒。

        自动化运行用 ``asyncio.create_task`` 起后台任务，若进程 / 测试事件循环关闭时
        不显式收尾，任务可能仍在写库：aiosqlite 工作线程收尾时会把结果
        ``call_soon_threadsafe`` 投递到已关闭的 loop（Event loop is closed），连接也
        会在 GC 时才被清理。这里在引擎 dispose 之前取消并等待它们退出；等待有上限，
        任务若忽略取消（例如在 ``CancelledError`` 处理里继续 await）也不能拖死 dispose。

        测试夹具可能在新的事件循环里调 ``dispose()``：只取消 / await 属于当前 loop 的
        任务；别的 loop 上的任务跨 loop cancel / await 会抛 RuntimeError / ValueError，
        不能让 dispose 因此中断。那个 loop 还活着就线程安全地请求取消，已关闭则跳过。

        首次调用即置位关闭标志：之后 ``_start`` 不再启动新的后台执行任务。
        """
        self._closed = True
        current = asyncio.get_running_loop()
        local: list[asyncio.Task[Any]] = []
        for task in list(self._background):
            if task.done():
                continue
            loop = task.get_loop()
            if loop is current:
                local.append(task)
                continue
            if not loop.is_closed():
                with contextlib.suppress(Exception):
                    loop.call_soon_threadsafe(task.cancel)
        for task in local:
            task.cancel()
        try:
            # 空列表传给 asyncio.wait 会 ValueError；有任务时最多等 timeout 秒。
            if local:
                await asyncio.wait(local, timeout=timeout)
        finally:
            self._background.clear()

    async def _start(self, row: Automation, *, trigger: str) -> dict[str, Any]:
        # 服务已关闭（容器 dispose 中 / 之后）：不再起新的后台执行任务。
        if self._closed:
            raise ValidationError(_SERVICE_CLOSED_REASON, details={"reason": "closed"})
        # 上一轮还在跑：记一条跳过，不并行叠跑同一条自动化。
        await self._settle_if_task_finished(row.id)
        running = await self._repository.running_run(row.id)
        if running is not None:
            skipped = await self._repository.create_run(
                automation_id=row.id,
                status=AutomationRunStatus.SKIPPED.value,
                reason=_SKIPPED_PREVIOUS_RUNNING,
                trigger=trigger,
            )
            return skipped.to_dict()

        mode = normalize_mode(row.permission_mode)
        # 运行不得超出保存的权限：不支持该模式的 Agent 直接失败，不静默降级。
        ensure_permission_mode_supported(row.agent, mode, action="running")
        agent_handle = await self._ensure_runtime_agent(row.agent)
        capabilities = await self._capabilities.snapshot_for(row.agent)
        task = await self._tasks.create(
            task_id=uuid.uuid4(),
            description=row.prompt,
            priority=100,
            project_id=None,
            agent_id=agent_handle.id if agent_handle is not None else None,
            decision_mode=DecisionMode.AUTO,
            permission_mode=PermissionMode(mode),
            origin=TaskOrigin.AUTOMATION,
            agent_capabilities=capabilities,
            workspace_root=row.working_directory or None,
            automation_id=row.id,
        )
        history = await self._repository.create_run(
            automation_id=row.id,
            status=AutomationRunStatus.RUNNING.value,
            task_id=task.id,
            trigger=trigger,
        )
        await self._repository.update(row.id, last_run_at=datetime.now(timezone.utc))
        if trigger == "manual" and row.trigger == AutomationTrigger.SCHEDULED.value:
            # 立即运行不改变下一次定时；只更新 last_run_at。
            pass
        background = asyncio.create_task(self._execute(task, history))
        self._background.add(background)
        background.add_done_callback(self._background.discard)
        return history.to_dict()

    async def _settle_if_task_finished(self, automation_id: uuid.UUID) -> None:
        running = await self._repository.running_run(automation_id)
        if running is None or running.task_id is None:
            return
        try:
            task = await self._tasks.get(running.task_id)
        except Exception:  # noqa: BLE001 - 任务被删时把记录收敛为失败
            await self._repository.update_run(
                running.id,
                status=AutomationRunStatus.FAILED.value,
                finished_at=datetime.now(timezone.utc),
                reason="关联任务已不存在",
            )
            return
        status = _TASK_STATUS_TO_RUN.get(task.status)
        if status is not None:
            await self._repository.update_run(
                running.id,
                status=status,
                finished_at=datetime.now(timezone.utc),
            )

    async def _ensure_paid_allowed(self, task: Task) -> None:
        """共享启动层拦截：自动化没有本人授权，不能启动内置付费来源。

        关闭付费来源时自备与原生路径照常运行；命中付费来源且无授权时抛
        `grant_denied`，由 `_execute` 落成失败历史（用户能在运行记录里看到原因）。
        """
        commerce = getattr(self._container, "commerce", None)
        if commerce is None:
            return
        if str(getattr(task, "model_source", "") or "") != "flux":
            return
        commerce.ensure_paid_start_allowed(origin="automation", grant_id=None)

    async def _execute(self, task: Task, history: AutomationRun) -> None:
        try:
            await self._ensure_paid_allowed(task)
            await self.run_task(task)
        except asyncio.CancelledError:
            # CancelledError 在 3.8+ 不是 Exception 子类：不显式收尾的话历史会一直停在
            # running。关闭 / 取消后台执行按失败记录（与用户主动取消任务的 CANCELLED 区分）。
            # 用 shield 保护收尾写库：aclose 取消本任务时，标记动作本身不能被一起取消，
            # 否则历史仍会停在 running。标记失败只记日志，最后仍重新抛出取消。
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(self._mark_cancelled_run(task, history))
            raise
        except Exception as exc:  # noqa: BLE001 - 执行器失败必须落成失败历史
            message = getattr(exc, "message", None) or str(exc) or "自动化运行失败"
            await self._repository.update_run(
                history.id,
                status=AutomationRunStatus.FAILED.value,
                finished_at=datetime.now(timezone.utc),
                reason=message,
            )
            logger.warning(
                "automation.run.failed automation=%s error=%s", history.automation_id, message
            )
            return
        # 执行器只负责启动时任务仍是 running；终态由 record_task_terminal 收敛。
        try:
            fresh = await self._tasks.get(task.id)
        except Exception:  # noqa: BLE001 - 任务被删
            return
        status = _TASK_STATUS_TO_RUN.get(fresh.status)
        if status is not None:
            await self._repository.update_run(
                history.id,
                status=status,
                finished_at=datetime.now(timezone.utc),
            )

    async def _mark_cancelled_run(self, task: Task, history: AutomationRun) -> None:
        """取消收尾：自动化历史与任务都记为失败（原因「已取消」）。

        由 `_execute` 用 ``asyncio.shield`` 保护，避免 aclose 的取消把写库也中断。
        任何写库失败都只记日志——调用方必须继续抛出 CancelledError。
        """
        try:
            await self._repository.update_run(
                history.id,
                status=AutomationRunStatus.FAILED.value,
                finished_at=datetime.now(timezone.utc),
                reason=_CANCELLED_REASON,
            )
        except Exception:  # noqa: BLE001 - 写库失败不能吞掉取消
            logger.warning(
                "automation.run.cancel_mark_failed automation=%s",
                history.automation_id,
                exc_info=True,
            )
        try:
            await self._mark_task_failed_if_active(task.id)
        except Exception:  # noqa: BLE001 - 写库失败不能吞掉取消
            logger.warning(
                "automation.task.cancel_mark_failed task=%s",
                getattr(task, "id", None),
                exc_info=True,
            )

    async def _mark_task_failed_if_active(self, task_id: uuid.UUID) -> None:
        """取消时把仍在运行的任务收成失败；已是终态的不再改动。"""
        if self._tasks is None:
            return
        fresh = await self._tasks.get(task_id)
        terminal = {
            TaskStatus.COMPLETED.value,
            TaskStatus.FAILED.value,
            TaskStatus.CANCELLED.value,
        }
        if str(getattr(fresh, "status", "")) in terminal:
            return
        await self._tasks.set_status(task_id, TaskStatus.FAILED)

    async def _default_run_task(self, task: Task) -> Any:
        if self._container is None:
            return None
        return await self._container.task_run_service.start(task)

    async def _ensure_runtime_agent(self, runtime: str) -> Any:
        """为 CLI runtime 找一个可用 Agent 档案；内置 DSH 允许无档案（走默认 runtime）。"""
        if runtime == DEFAULT_RUNTIME:
            existing = self._find_runtime_agent(runtime)
            return existing
        existing = self._find_runtime_agent(runtime)
        if existing is not None:
            return existing
        handle = await self._agents.create(
            AgentSpec(
                name=f"automation-{runtime}",
                role=AgentRole.DEVELOPER,
                description="自动化运行使用的系统 Agent 档案",
                runtime=runtime,
                kind=AGENT_KIND_LOCAL,
                permissions=frozenset(_AUTOMATION_AGENT_PERMISSIONS),
            )
        )
        return handle

    def _find_runtime_agent(self, runtime: str) -> Any:
        matches = [
            handle
            for handle in self._agents.list()
            if str(getattr(getattr(handle, "spec", None), "runtime", "")) == runtime
        ]
        if not matches:
            return None
        return min(matches, key=lambda handle: handle.id.int)

    # --- 校验 ---

    @staticmethod
    def _require_agent(value: Any) -> str:
        agent = str(value or "").strip()
        if agent not in KNOWN_RUNTIMES:
            raise ValidationError(
                f"未知的执行 Agent：{value}",
                details={"agent": value, "known": list(KNOWN_RUNTIMES)},
            )
        return agent

    @staticmethod
    def _require_trigger(value: Any) -> str:
        trigger = str(value or "").strip() or AutomationTrigger.MANUAL.value
        if trigger not in {item.value for item in AutomationTrigger}:
            raise ValidationError("trigger 只支持 scheduled / manual", details={"trigger": value})
        return trigger

    @staticmethod
    def _working_directory(value: Any) -> str:
        text = str(value or "").strip()
        if not text:
            return ""
        path = Path(text).expanduser()
        if not path.is_dir():
            raise ValidationError(
                f"工作目录不存在或不是目录：{text}", details={"working_directory": text}
            )
        return str(path.resolve())


def permission_cannot_exceed(saved: str | None) -> str:
    """给 API 用的权限越权中文说明（运行中任务不能超过自动化保存的模式）。"""
    mode = normalize_mode(saved)
    label = MODE_LABELS.get(mode, mode)
    return (
        f"该任务由自动化创建，权限不能高于自动化保存的「{label}」模式；"
        "需要更高权限请先编辑自动化本身。"
    )


__all__ = ["AutomationService", "permission_cannot_exceed", "permission_rank"]
