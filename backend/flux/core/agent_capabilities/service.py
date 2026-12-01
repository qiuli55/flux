"""按执行 Agent 独立存储的五个附加能力开关（R5）。

已知执行 Agent：codex / opencode / claude-code / dsh。没有数据库行时返回默认值，
不靠全局总开关；「应用到全部」只是便捷写入，不会把存储合并成一份。

运行中的会话不读这里的实时值：任务创建 / 启动时把快照写进 ``tasks.agent_capabilities``，
设置页的改动从下一次会话开始生效。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.core.desktop_host import DesktopHostService
from flux.enums import PermissionMode
from flux.errors import NotFoundError, PermissionDeniedError, ValidationError
from flux.logging import get_logger
from flux.models.agent_capability import AgentCapability

logger = get_logger(__name__)

#: 已知执行 Agent（顺序即设置页展示顺序）。
KNOWN_CAPABILITY_AGENTS: tuple[str, ...] = ("codex", "opencode", "claude-code", "dsh")

#: 五个开关的字段名（与 API 契约一致）。
AGENT_CAPABILITY_FIELDS: tuple[str, ...] = (
    "report_progress",
    "pop_choices",
    "builtin_browser",
    "desktop_control",
    "create_automations",
)

#: 默认值：只有「弹选择题」默认开，其余默认关。
AGENT_CAPABILITY_DEFAULTS: dict[str, bool] = {
    "report_progress": False,
    "pop_choices": True,
    "builtin_browser": False,
    "desktop_control": False,
    "create_automations": False,
}

#: 桌面宿主不在线时的中文说明：能力已接通，但不是「尚未就绪」，而是需要电脑。
DESKTOP_CONTROL_OFFLINE_REASON = "需要电脑：桌面控制只在本机 Electron 桌面进程在线时可用。"

#: 桌面控制已接通且宿主在线时的说明：控制前仍需用户用系统选择器明确分享。
DESKTOP_CONTROL_READY_REASON = (
    "已接通：每次控制前都需要你用系统选择器分享一个窗口或一块屏幕，"
    "Agent 只能操作被分享的范围，不会默认控制整个桌面。"
)

#: 兼容旧名字：不再表示「尚未就绪」，只表示宿主不在线。
DESKTOP_CONTROL_REASON = DESKTOP_CONTROL_OFFLINE_REASON


def desktop_control_reason(online: bool = False) -> str:
    return DESKTOP_CONTROL_READY_REASON if online else DESKTOP_CONTROL_OFFLINE_REASON


def default_capabilities() -> dict[str, bool]:
    return dict(AGENT_CAPABILITY_DEFAULTS)


def _normalize(values: Mapping[str, Any] | None) -> dict[str, bool]:
    """缺失键补默认值；只接受布尔，其他类型按校验失败处理。"""
    result = default_capabilities()
    for key, value in (values or {}).items():
        if key not in AGENT_CAPABILITY_DEFAULTS:
            continue
        if not isinstance(value, bool):
            raise ValidationError(
                f"开关 {key} 必须是布尔值", details={"field": key, "value": value}
            )
        result[key] = value
    return result


class AgentCapabilityService:
    """``agent_capabilities`` 表的读写与能力判定。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        desktop_hosts: DesktopHostService | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._desktop_hosts = desktop_hosts

    async def get(self, agent: str) -> dict[str, Any]:
        """取一个 Agent 的开关；没有行也带默认值。未知 Agent 404。"""
        key = self._validate_agent(agent)
        async with self._session_factory() as session:
            row = await session.scalar(select(AgentCapability).where(AgentCapability.agent == key))
        values = default_capabilities()
        if row is not None:
            values.update({field: bool(getattr(row, field)) for field in AGENT_CAPABILITY_FIELDS})
        return self._view(key, values)

    async def list(self) -> list[dict[str, Any]]:
        """列出全部已知 Agent（数据库缺行也补默认值）。"""
        async with self._session_factory() as session:
            rows = list(await session.scalars(select(AgentCapability)))
        by_agent = {row.agent: row for row in rows}
        items: list[dict[str, Any]] = []
        for agent in KNOWN_CAPABILITY_AGENTS:
            values = default_capabilities()
            row = by_agent.get(agent)
            if row is not None:
                values.update(
                    {field: bool(getattr(row, field)) for field in AGENT_CAPABILITY_FIELDS}
                )
            items.append(self._view(agent, values))
        return items

    async def update(self, agent: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """按 Agent 更新字段子集（只落库，不触发任何运行时动作）。"""
        key = self._validate_agent(agent)
        normalized = _normalize(
            {field: changes[field] for field in AGENT_CAPABILITY_FIELDS if field in changes}
        )
        async with self._session_factory() as session:
            row = await session.scalar(select(AgentCapability).where(AgentCapability.agent == key))
            if row is None:
                row = AgentCapability(agent=key, **normalized)
                session.add(row)
            else:
                for field in AGENT_CAPABILITY_FIELDS:
                    if field in changes:
                        setattr(row, field, normalized[field])
            await session.commit()
            await session.refresh(row)
            values = {field: bool(getattr(row, field)) for field in AGENT_CAPABILITY_FIELDS}
        logger.info("agent_capabilities.update agent=%s keys=%s", key, sorted(changes))
        # 关闭浏览器 / 桌面必须立即生效：拆掉该 Agent 正在跑的浏览器会话与分享，
        # 不等下一次工具调用。
        await self._teardown_disabled(key, changes)
        return self._view(key, values)

    async def _teardown_disabled(self, agent: str, changes: Mapping[str, Any]) -> None:
        if self._desktop_hosts is None:
            return
        browser_off = changes.get("builtin_browser") is False
        desktop_off = changes.get("desktop_control") is False
        if browser_off or desktop_off:
            await self._desktop_hosts.disconnect_runtime(
                agent, browser=browser_off, desktop=desktop_off
            )

    async def apply_all(self, values: Mapping[str, Any]) -> list[dict[str, Any]]:
        """把同一组值写入全部已知 Agent；仍然是逐行存储，不是全局单例。"""
        normalized = _normalize(values)
        async with self._session_factory() as session:
            rows = {row.agent: row for row in await session.scalars(select(AgentCapability))}
            for agent in KNOWN_CAPABILITY_AGENTS:
                row = rows.get(agent)
                if row is None:
                    session.add(AgentCapability(agent=agent, **normalized))
                else:
                    for field in AGENT_CAPABILITY_FIELDS:
                        setattr(row, field, normalized[field])
            await session.commit()
        logger.info("agent_capabilities.apply_all agents=%d", len(KNOWN_CAPABILITY_AGENTS))
        for agent in KNOWN_CAPABILITY_AGENTS:
            await self._teardown_disabled(agent, normalized)
        return await self.list()

    async def snapshot_for(self, agent: str | None) -> dict[str, bool]:
        """会话启动时的快照；未知 Agent 按内置 DSH 的默认值处理，不阻断建任务。"""
        key = str(agent or "dsh")
        if key not in KNOWN_CAPABILITY_AGENTS:
            return default_capabilities()
        try:
            view = await self.get(key)
        except NotFoundError:  # pragma: no cover - 上面已挡掉未知值
            return default_capabilities()
        return {field: bool(view[field]) for field in AGENT_CAPABILITY_FIELDS}

    def _view(self, agent: str, values: Mapping[str, bool]) -> dict[str, Any]:
        # 桌面控制能力已接通：宿主在线即可用；不在线时用中文说明「需要电脑」，
        # 不再返回「尚未就绪」。
        online = bool(self._desktop_hosts and self._desktop_hosts.is_online())
        return {
            "agent": agent,
            **{field: bool(values[field]) for field in AGENT_CAPABILITY_FIELDS},
            "desktop_control_available": online,
            "desktop_control_reason": desktop_control_reason(online),
        }

    @staticmethod
    def _validate_agent(agent: str) -> str:
        key = str(agent or "").strip()
        if key not in KNOWN_CAPABILITY_AGENTS:
            raise NotFoundError(
                f"未知的执行 Agent：{agent}",
                details={"agent": agent, "known": list(KNOWN_CAPABILITY_AGENTS)},
            )
        return key


# --- 能力判定（工具层 / 审批层共用；快照可为空，空 = 默认值） ---


def capability_values(snapshot: Mapping[str, Any] | None) -> dict[str, bool]:
    return _normalize(snapshot)


def pop_choices_enabled(snapshot: Mapping[str, Any] | None) -> bool:
    return capability_values(snapshot)["pop_choices"]


def ensure_browser_allowed(snapshot: Mapping[str, Any] | None) -> None:
    """内置浏览器开关关闭时中文拒绝 Agent 操作浏览器（含 browser.open）。"""
    if capability_values(snapshot)["builtin_browser"]:
        return
    raise PermissionDeniedError(
        "当前执行 Agent 未开启「操作内置浏览器」，已拒绝本次浏览器操作。"
        "请在设置 → 执行 Agent 中打开该开关后再试。",
        code="builtin_browser_disabled",
        details={"capability": "builtin_browser"},
    )


def ensure_desktop_allowed(snapshot: Mapping[str, Any] | None) -> None:
    """只按会话快照判断「是否打开了操作桌面」；在线 / 分享 / 坐标由工具层继续校验。"""
    if not capability_values(snapshot)["desktop_control"]:
        raise PermissionDeniedError(
            "当前执行 Agent 未开启「操作桌面」，已拒绝本次桌面操作。"
            "请在设置 → 执行 Agent 中打开该开关后再试。",
            code="desktop_control_disabled",
            details={"capability": "desktop_control"},
        )


def ensure_automation_creation_allowed(snapshot: Mapping[str, Any] | None) -> None:
    """Agent 来源创建自动化时检查「创建定时任务」开关。"""
    if capability_values(snapshot)["create_automations"]:
        return
    raise PermissionDeniedError(
        "当前执行 Agent 未开启「创建定时任务」，不能把本次配置保存为自动化。"
        "请让用户在自动化页面手动新建，或在设置 → 执行 Agent 中打开该开关。",
        code="create_automations_disabled",
        details={"capability": "create_automations"},
    )


#: 权限高低顺序：plan < normal < full < unattended（R6 自动化不得越权）。
PERMISSION_ORDER: tuple[str, ...] = tuple(mode.value for mode in PermissionMode)


def permission_rank(mode: str | None) -> int:
    value = str(mode or "normal")
    try:
        return PERMISSION_ORDER.index(value)
    except ValueError:
        return PERMISSION_ORDER.index("normal")


__all__ = [
    "AGENT_CAPABILITY_DEFAULTS",
    "AGENT_CAPABILITY_FIELDS",
    "DESKTOP_CONTROL_OFFLINE_REASON",
    "DESKTOP_CONTROL_READY_REASON",
    "DESKTOP_CONTROL_REASON",
    "KNOWN_CAPABILITY_AGENTS",
    "PERMISSION_ORDER",
    "AgentCapabilityService",
    "capability_values",
    "default_capabilities",
    "desktop_control_reason",
    "ensure_automation_creation_allowed",
    "ensure_browser_allowed",
    "ensure_desktop_allowed",
    "permission_rank",
    "pop_choices_enabled",
]
