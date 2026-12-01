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
        """启动对账：过期 next_run 不补跑每一拍，只记一条跳过并移到未来周期。"""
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

    async def aclose(self) -> None:
        """服务关闭：取消并等待自己起的后台执行任务。

        自动化运行用 ``asyncio.create_task`` 起后台任务，若进程 / 测试事件循环关闭时
        不显式收尾，任务可能仍在写库：aiosqlite 工作线程收尾时会把结果
        ``call_soon_threadsafe`` 投递到已关闭的 loop（Event loop is closed），连接也
        会在 GC 时才被清理。这里在引擎 dispose 之前取消并等待它们退出。

        测试夹具可能在新的事件循环里调 ``dispose()``：只取消 / await 属于当前 loop 的
        任务；别的 loop 上的任务跨 loop cancel / gather 会抛 RuntimeError / ValueError，
        不能让 dispose 因此中断。那个 loop 还活着就线程安全地请求取消，已关闭则跳过。
        """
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
        if local:
            await asyncio.gather(*local, return_exceptions=True)
        self._background.clear()

    async def _start(self, row: Automation, *, trigger: str) -> dict[str, Any]:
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

    async def _execute(self, task: Task, history: AutomationRun) -> None:
        try:
            await self.run_task(task)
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
