"""本机 Electron 桌面宿主登记、命令通道与桌面分享范围（R8）。

桌面端在本地后端就绪后以 ``X-Flux-Desktop: 1`` 登记并维持心跳；后端只在内存里
记「最近一次心跳」，过期或主动注销即视为不在线。Web 端没有桌面宿主，所有涉及
Agent 浏览器与桌面控制的调用都必须得到中文「需要电脑」，不能假装成功。

命令通道是一条**异步往返**：Agent 工具把命令入队，桌面端轮询 ``/desktop/commands/next``
取走、执行，再回传结果；工具等待结果，超时按失败处理。测试可以注入假宿主，
直接覆盖「桌面端真的执行了」的成功路径。

分享范围只在这里做**纯逻辑**校验与坐标夹紧：未分享拒绝、越界坐标夹到范围内、
分享结束立即拒绝。真正的输入注入在桌面端主进程调用本机能力完成。
"""

from __future__ import annotations

import asyncio
import math
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from flux.errors import ConflictError, PermissionDeniedError, ValidationError
from flux.logging import get_logger

logger = get_logger(__name__)

#: 心跳有效期：超过这个时间没再来心跳就视为电脑不在线。
DEFAULT_HOST_TTL_SECONDS = 15.0
#: Agent 命令默认等待桌面端回传结果的时长。
DEFAULT_COMMAND_TIMEOUT_SECONDS = 30.0
#: 关闭开关 / 会话结束时的拆除命令只等这么久，不能把拒绝路径拖住。
TEARDOWN_TIMEOUT_SECONDS = 3.0

#: 桌面宿主不在线时的统一中文说明（工具与状态接口共用）。
DESKTOP_OFFLINE_MESSAGE = (
    "需要电脑：Agent 浏览器与桌面控制只在本机 Electron 桌面进程在线时可用，"
    "请先在电脑上打开 Flux 桌面端。"
)

#: 桌面控制已接通、但用户还没分享时的中文说明。
DESKTOP_SHARE_REQUIRED_MESSAGE = (
    "尚未分享桌面范围：请先在电脑上用系统选择器分享一个窗口或一块屏幕，Agent 只能操作被分享的范围。"
)

BROWSER_COMMAND_KINDS: frozenset[str] = frozenset(
    {
        "browser.open",
        "browser.navigate",
        "browser.back",
        "browser.forward",
        "browser.reload",
        "browser.read",
        "browser.screenshot",
        "browser.click",
        "browser.type",
        "browser.scroll",
        "browser.close",
    }
)

DESKTOP_COMMAND_KINDS: frozenset[str] = frozenset(
    {
        "desktop.share",
        "desktop.share.end",
        "desktop.input",
        "desktop.screenshot",
    }
)

INPUT_ACTIONS: frozenset[str] = frozenset({"click", "type", "key", "scroll"})

SHARE_KINDS: frozenset[str] = frozenset({"window", "screen", "region"})


def clamp_point(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    """把 Agent 给的相对坐标夹到分享范围内（纯函数，单测不依赖真实屏幕）。

    坐标必须落在 ``[0, width)`` × ``[0, height)``；越界不报错而是夹紧，
    保证 Agent 永远不会点到分享范围之外。
    """
    if width <= 0 or height <= 0:
        raise ValidationError("分享范围尺寸无效", details={"width": width, "height": height})
    try:
        nx = float(x)
        ny = float(y)
    except (TypeError, ValueError) as exc:
        raise ValidationError("坐标必须是数字", details={"x": x, "y": y}) from exc
    if not math.isfinite(nx) or not math.isfinite(ny):
        raise ValidationError("坐标必须是有限数字", details={"x": x, "y": y})
    return (
        min(max(0, int(round(nx))), width - 1),
        min(max(0, int(round(ny))), height - 1),
    )


def _anchor_point(params: dict[str, Any], region: Any) -> tuple[int, int]:
    """为键盘 / 滚轮取一个范围内的锚点：有坐标就夹紧，没有就用范围中心。"""
    x = params.get("x")
    y = params.get("y")
    if x is None and y is None:
        x, y = region.width // 2, region.height // 2
    elif x is None:
        x = region.width // 2
    elif y is None:
        y = region.height // 2
    return clamp_point(x, y, region.width, region.height)


def parse_share_region(session_key: str, data: Any) -> ShareRegion:
    """把桌面端回传的分享结果解析成受信范围；字段不完整一律拒绝，不默认整屏。"""
    if not isinstance(data, dict):
        raise ValidationError("桌面端返回的分享结果格式不正确", details={"session": session_key})
    kind = str(data.get("kind") or "").strip()
    if kind not in SHARE_KINDS:
        raise ValidationError(
            "分享类型无效：只支持窗口 / 屏幕 / 区域",
            details={"kind": data.get("kind"), "allowed": sorted(SHARE_KINDS)},
        )
    try:
        width = int(data.get("width") or 0)
        height = int(data.get("height") or 0)
        x = int(data.get("x") or 0)
        y = int(data.get("y") or 0)
        scale = float(data.get("scale_factor") or 1.0)
    except (TypeError, ValueError) as exc:
        raise ValidationError("分享范围数值无效", details={"data": data}) from exc
    if width <= 0 or height <= 0:
        raise ValidationError("分享范围宽高必须大于 0", details={"width": width, "height": height})
    if not math.isfinite(scale) or scale <= 0:
        raise ValidationError("分享范围缩放比例无效", details={"scale_factor": scale})
    return ShareRegion(
        session_key=session_key,
        source_id=str(data.get("source_id") or ""),
        kind=kind,
        x=x,
        y=y,
        width=width,
        height=height,
        scale_factor=scale,
        label=str(data.get("label") or ""),
    )


@dataclass
class ShareRegion:
    """用户通过系统选择器明确分享给 Agent 的范围（相对坐标的坐标系）。"""

    session_key: str
    source_id: str
    kind: str
    x: int
    y: int
    width: int
    height: int
    scale_factor: float = 1.0
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_key": self.session_key,
            "source_id": self.source_id,
            "kind": self.kind,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "scale_factor": self.scale_factor,
            "label": self.label,
        }


@dataclass
class DesktopCommand:
    """一条等待桌面端执行的命令；future 用来把结果送回等待中的 Agent。"""

    id: str
    kind: str
    session_key: str
    payload: dict[str, Any]
    future: asyncio.Future[dict[str, Any]] = field(repr=False)
    created_at: float = field(default_factory=time.monotonic)

    def wire(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "session_key": self.session_key,
            "payload": self.payload,
        }


class DesktopHostService:
    """桌面宿主在线状态、命令往返与分享范围（进程内，不落库）。"""

    def __init__(
        self,
        *,
        ttl_seconds: float = DEFAULT_HOST_TTL_SECONDS,
        command_timeout_seconds: float = DEFAULT_COMMAND_TIMEOUT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = max(1.0, float(ttl_seconds))
        self._command_timeout = max(0.1, float(command_timeout_seconds))
        self._clock = clock
        self._host_id = ""
        self._last_seen = 0.0
        self._capabilities: list[str] = []
        self._commands: dict[str, DesktopCommand] = {}
        self._queue: deque[str] = deque()
        self._shares: dict[str, ShareRegion] = {}
        #: 会话 → 运行时（dsh / codex…）：关闭某个 Agent 的开关时只拆它自己的会话。
        self._session_runtimes: dict[str, str] = {}
        #: 测试注入的假宿主：直接执行命令并回传结果，不经过轮询端点。
        self._fake_host: Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]] | None = (
            None
        )

    # --- 宿主登记 ---

    def heartbeat(self, host_id: str, capabilities: list[str] | None = None) -> dict[str, Any]:
        key = str(host_id or "").strip()
        if not key:
            raise ValidationError("桌面宿主标识不能为空", details={"host_id": host_id})
        self._host_id = key
        self._last_seen = self._clock()
        self._capabilities = sorted({str(item) for item in (capabilities or [])})
        return self.status()

    def unregister(self, host_id: str | None = None) -> dict[str, Any]:
        key = str(host_id or "").strip()
        if key and key != self._host_id:
            return self.status()
        self._host_id = ""
        self._last_seen = 0.0
        self._capabilities = []
        self._shares.clear()
        self._fail_pending("桌面端已注销，操作未完成。")
        return self.status()

    def is_online(self) -> bool:
        if not self._host_id or self._last_seen <= 0:
            return False
        return (self._clock() - self._last_seen) <= self._ttl

    def status(self) -> dict[str, Any]:
        online = self.is_online()
        return {
            "online": online,
            "host_id": self._host_id if online else "",
            "last_seen_seconds": (
                round(max(0.0, self._clock() - self._last_seen), 3) if self._last_seen else None
            ),
            "ttl_seconds": self._ttl,
            "capabilities": list(self._capabilities) if online else [],
            "reason": "" if online else DESKTOP_OFFLINE_MESSAGE,
        }

    def require_online(self) -> None:
        if not self.is_online():
            raise ConflictError(DESKTOP_OFFLINE_MESSAGE, code="desktop_host_offline")

    # --- 测试注入 ---

    def register_fake_host(
        self, responder: Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]]
    ) -> None:
        """测试用假宿主：登记为在线，命令直接交给它执行并回传结果。"""
        self._fake_host = responder
        self.heartbeat("fake-desktop-host", ["browser", "desktop"])

    def clear_fake_host(self) -> None:
        self._fake_host = None

    # --- 命令往返 ---

    async def dispatch(
        self,
        kind: str,
        session_key: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """把命令交给桌面端并等待结果；不在线或超时都返回中文失败。"""
        self.require_online()
        body = dict(payload or {})
        if self._fake_host is not None:
            result = await self._fake_host(kind, session_key, body)
            if not isinstance(result, dict):
                raise ConflictError(
                    "桌面端返回的结果格式不正确，操作未完成。",
                    code="desktop_command_invalid",
                )
            return result

        loop = asyncio.get_running_loop()
        command_id = uuid.uuid4().hex
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        command = DesktopCommand(
            id=command_id,
            kind=kind,
            session_key=session_key,
            payload=body,
            future=future,
        )
        self._commands[command_id] = command
        self._queue.append(command_id)
        logger.debug(
            "desktop.command.enqueue kind=%s session=%s id=%s", kind, session_key, command_id
        )
        try:
            return await asyncio.wait_for(future, timeout=timeout or self._command_timeout)
        except asyncio.TimeoutError as exc:
            raise ConflictError(
                "桌面端在限定时间内没有返回结果，本次操作未完成。",
                code="desktop_command_timeout",
                details={"kind": kind},
            ) from exc
        finally:
            self._commands.pop(command_id, None)

    async def next_command(self, *, wait: float = 0.0) -> dict[str, Any] | None:
        """桌面端取走最早的一条待执行命令；``wait`` 秒内没有就返回 None（长轮询）。"""
        deadline = self._clock() + max(0.0, float(wait))
        while True:
            if self._queue:
                command_id = self._queue.popleft()
                command = self._commands.get(command_id)
                if command is not None and not command.future.done():
                    return command.wire()
                continue
            if self._clock() >= deadline:
                return None
            await asyncio.sleep(0.05)

    def complete(
        self,
        command_id: str,
        *,
        ok: bool,
        data: dict[str, Any] | None = None,
        error: str = "",
    ) -> bool:
        """桌面端回传命令结果；未知 / 已超时的命令按过期处理，返回 False。"""
        command = self._commands.get(command_id)
        if command is None or command.future.done():
            return False
        if ok:
            command.future.set_result(dict(data or {}))
        else:
            command.future.set_exception(
                ConflictError(
                    str(error or "桌面端执行失败，本次操作未完成。"),
                    code="desktop_command_failed",
                )
            )
        return True

    def _fail_pending(self, message: str) -> None:
        for command in list(self._commands.values()):
            if not command.future.done():
                command.future.set_exception(
                    ConflictError(message, code="desktop_command_cancelled")
                )
        self._commands.clear()
        self._queue.clear()

    # --- 分享范围 ---

    def share_for(self, session_key: str) -> ShareRegion | None:
        if not self.is_online():
            return None
        return self._shares.get(session_key)

    def require_share(self, session_key: str) -> ShareRegion:
        if not self.is_online():
            raise ConflictError(DESKTOP_OFFLINE_MESSAGE, code="desktop_host_offline")
        share = self._shares.get(session_key)
        if share is None:
            raise PermissionDeniedError(
                DESKTOP_SHARE_REQUIRED_MESSAGE, code="desktop_share_required"
            )
        return share

    def remember_share(self, session_key: str, raw: Any) -> ShareRegion:
        region = parse_share_region(session_key, raw)
        self._shares[session_key] = region
        logger.info(
            "desktop.share.remember session=%s kind=%s %dx%d",
            session_key,
            region.kind,
            region.width,
            region.height,
        )
        return region

    def end_share(self, session_key: str) -> bool:
        removed = self._shares.pop(session_key, None) is not None
        if removed:
            logger.info("desktop.share.end session=%s", session_key)
        return removed

    async def request_share(self, session_key: str, *, timeout: float | None = None) -> ShareRegion:
        """命令桌面端弹出系统选择器分享范围；用户取消时返回中文失败。"""
        result = await self.dispatch("desktop.share", session_key, {}, timeout=timeout)
        if not bool(result.get("shared")):
            raise PermissionDeniedError(
                str(result.get("message") or "用户取消了分享，Agent 不能操作桌面。"),
                code="desktop_share_cancelled",
            )
        return self.remember_share(session_key, result)

    async def session_input(
        self,
        session_key: str,
        action: str,
        params: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """在已分享范围内执行输入动作；坐标先夹紧，绝不落到范围之外。"""
        region = self.require_share(session_key)
        if action not in INPUT_ACTIONS:
            raise ValidationError(
                f"未知的桌面输入动作：{action}",
                details={"action": action, "allowed": sorted(INPUT_ACTIONS)},
            )
        payload: dict[str, Any] = {"action": action, "region": region.to_dict()}
        if action == "click":
            px, py = clamp_point(params.get("x"), params.get("y"), region.width, region.height)
            payload.update({"x": px, "y": py, "button": str(params.get("button") or "left")})
        elif action == "scroll":
            payload.update(
                {
                    "delta_x": int(params.get("delta_x") or 0),
                    "delta_y": int(params.get("delta_y") or 0),
                }
            )
            # 滚轮也必须限定在分享范围内：调用方没给坐标就用范围中心，
            # 注入器会先把指针移到这里再滚动。
            px, py = _anchor_point(params, region)
            payload.update({"x": px, "y": py})
        elif action == "type":
            text = str(params.get("text") or "")
            if not text:
                raise ValidationError("text 不能为空", details={"param": "text"})
            payload["text"] = text
            # 键盘输入需要一个范围内的激活锚点；注入器会先确认目标在范围内。
            px, py = _anchor_point(params, region)
            payload.update({"x": px, "y": py})
        elif action == "key":
            key = str(params.get("key") or "").strip()
            if not key:
                raise ValidationError("key 不能为空", details={"param": "key"})
            payload["key"] = key
            px, py = _anchor_point(params, region)
            payload.update({"x": px, "y": py})
        return await self.dispatch("desktop.input", session_key, payload, timeout=timeout)

    def note_session(self, session_key: str, runtime: str) -> None:
        """记录会话所属运行时，供关闭开关时精确拆除。"""
        if session_key:
            self._session_runtimes[session_key] = str(runtime or "dsh")

    async def disconnect_runtime(
        self, runtime: str, *, browser: bool = True, desktop: bool = True
    ) -> int:
        """某个 Agent 的开关被关闭时，立即拆掉它所有在跑的浏览器 / 分享会话。"""
        target = str(runtime or "dsh")
        sessions = [key for key, value in self._session_runtimes.items() if value == target]
        for session_key in sessions:
            await self.disconnect_session(session_key, browser=browser, desktop=desktop)
        return len(sessions)

    async def disconnect_session(
        self, session_key: str, *, browser: bool = True, desktop: bool = True
    ) -> None:
        """关闭开关 / 会话结束时立即拆除浏览器与分享；失败不阻塞拒绝路径。"""
        if desktop:
            self.end_share(session_key)
        if browser and desktop:
            self._session_runtimes.pop(session_key, None)
        if not self.is_online():
            return
        kinds: list[str] = []
        if browser:
            kinds.append("browser.close")
        if desktop:
            kinds.append("desktop.share.end")
        for kind in kinds:
            try:
                await self.dispatch(kind, session_key, {}, timeout=TEARDOWN_TIMEOUT_SECONDS)
            except Exception:  # noqa: BLE001 - 拆除是尽力而为，不能反噬拒绝路径
                logger.debug("desktop teardown 未完成 kind=%s session=%s", kind, session_key)


__all__ = [
    "BROWSER_COMMAND_KINDS",
    "DESKTOP_COMMAND_KINDS",
    "DESKTOP_OFFLINE_MESSAGE",
    "DESKTOP_SHARE_REQUIRED_MESSAGE",
    "INPUT_ACTIONS",
    "SHARE_KINDS",
    "DesktopCommand",
    "DesktopHostService",
    "ShareRegion",
    "clamp_point",
    "parse_share_region",
]
