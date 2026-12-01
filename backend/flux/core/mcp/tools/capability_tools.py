"""执行 Agent 附加能力工具（R5 / R8）：浏览器 / 桌面 / 实时进度。

浏览器与桌面工具都做**两道**权限判断：

1. 会话启动时写进 ``tasks.agent_capabilities`` 的快照——打开只在下一次会话生效；
2. 当前落库值——关闭必须立即生效。快照已开但落库已关时，先拆除该 Run 的
   Agent 浏览器会话 / 桌面分享，再中文拒绝。

桌面控制还要求电脑在线（Electron 宿主心跳）且用户已用系统选择器明确分享范围；
未分享、分享结束、宿主掉线都返回中文失败，绝不假装执行成功。
"""

from __future__ import annotations

import contextlib
import uuid
from typing import Any
from urllib.parse import urlparse

from flux.core.agent_capabilities import capability_values
from flux.core.mcp.tools.base import (
    ToolContext,
    ToolSpec,
    optional_str,
    reject_unknown,
    require_str,
)
from flux.core.task_engine.repository import MessageDraft
from flux.enums import Capability, TaskMessageRole
from flux.errors import PermissionDeniedError, ValidationError
from flux.logging import get_logger

#: 浏览器命令的统一入口；所有动作都经桌面命令通道，不在后端假装执行。
_BROWSER_URL_SCHEMES = frozenset({"http", "https"})

logger = get_logger(__name__)


def _session_key(ctx: ToolContext) -> str:
    """Agent 浏览器 / 桌面分享按 Run 隔离；没有 Run 时按 Agent 身份隔离。"""
    run_id = getattr(ctx.identity, "run_id", None)
    if run_id:
        return f"run-{run_id}"
    return f"agent-{ctx.identity.agent_id}"


async def _runtime_name(ctx: ToolContext) -> str:
    """从当前 Run → Task → Agent 档案解析出运行时名（codex / dsh …）。"""
    run_id = getattr(ctx.identity, "run_id", None)
    if not run_id:
        return "dsh"
    container = ctx.container
    try:
        run = await container.run_repo.get(run_id)
    except Exception:  # noqa: BLE001 - 解析失败按默认运行时处理，不阻断拒绝路径
        return "dsh"
    task_id = getattr(run, "task_id", None)
    if task_id is None:
        return "dsh"
    try:
        task = await container.task_repo.get(task_id)
    except Exception:  # noqa: BLE001
        return "dsh"
    agent_id = getattr(task, "agent_id", None)
    if not agent_id:
        return "dsh"
    try:
        handle = container.agents.get(str(agent_id))
    except Exception:  # noqa: BLE001
        return "dsh"
    return str(getattr(getattr(handle, "spec", None), "runtime", None) or "dsh")


async def _current_capability(ctx: ToolContext, field: str) -> bool:
    runtime = await _runtime_name(ctx)
    try:
        view = await ctx.container.agent_capabilities.get(runtime)
    except Exception:  # noqa: BLE001 - 缺行 / 查询失败按默认关处理（fail-closed）
        return False
    return bool(view.get(field))


async def _enforce_browser(ctx: ToolContext) -> None:
    """快照 + 当前落库值双重判断；关闭时立即拆除该会话的 Agent 浏览器。"""
    snapshot = capability_values(ctx.identity.agent_capabilities)
    current = await _current_capability(ctx, "builtin_browser")
    key = _session_key(ctx)
    if not snapshot["builtin_browser"]:
        hint = "该开关现在已打开，但会在下一次对话生效。" if current else ""
        raise PermissionDeniedError(
            "当前执行 Agent 未开启「操作内置浏览器」，已拒绝本次浏览器操作。"
            "请在设置 → 执行 Agent 中打开该开关后再试。" + hint,
            code="builtin_browser_disabled",
            details={"capability": "builtin_browser", "next_session": current},
        )
    if not current:
        # 关闭必须立即生效：先拆掉正在跑的 Agent 浏览器会话，再拒绝后续命令。
        await ctx.container.desktop_hosts.disconnect_session(key, desktop=False)
        raise PermissionDeniedError(
            "「操作内置浏览器」已关闭，已立即停止 Agent 对内置浏览器的操作。",
            code="builtin_browser_disabled_now",
            details={"capability": "builtin_browser"},
        )


async def _enforce_desktop(ctx: ToolContext) -> None:
    """快照 + 当前落库值双重判断；关闭时立即结束分享并拒绝操作。"""
    snapshot = capability_values(ctx.identity.agent_capabilities)
    current = await _current_capability(ctx, "desktop_control")
    key = _session_key(ctx)
    if not snapshot["desktop_control"]:
        hint = "该开关现在已打开，但会在下一次对话生效。" if current else ""
        raise PermissionDeniedError(
            "当前执行 Agent 未开启「操作桌面」，已拒绝本次桌面操作。"
            "请在设置 → 执行 Agent 中打开该开关后再试。" + hint,
            code="desktop_control_disabled",
            details={"capability": "desktop_control", "next_session": current},
        )
    if not current:
        await ctx.container.desktop_hosts.disconnect_session(key, browser=False)
        raise PermissionDeniedError(
            "「操作桌面」已关闭，已立即停止 Agent 的桌面控制。",
            code="desktop_control_disabled_now",
            details={"capability": "desktop_control"},
        )


def _http_url(value: str | None) -> str:
    """只允许 http/https；别的协议（file / javascript / data）一律中文拒绝。"""
    url = (value or "").strip()
    if not url:
        raise ValidationError("url 不能为空", details={"param": "url"})
    parsed = urlparse(url)
    if parsed.scheme.lower() not in _BROWSER_URL_SCHEMES or not parsed.netloc:
        raise ValidationError(
            "内置浏览器只允许 http / https 地址",
            details={"url": url, "allowed": sorted(_BROWSER_URL_SCHEMES)},
        )
    return url


async def _browser_dispatch(ctx: ToolContext, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    await _enforce_browser(ctx)
    session_key = _session_key(ctx)
    runtime = await _runtime_name(ctx)
    ctx.container.desktop_hosts.note_session(session_key, runtime)
    result = await ctx.container.desktop_hosts.dispatch(kind, session_key, payload)
    return {**result, "session_key": session_key}


# --- 浏览器工具（Agent 独立会话，不碰用户当前工作台页面） ---


async def browser_open(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"url"})
    url = _http_url(optional_str(params, "url"))
    result = await _browser_dispatch(ctx, "browser.open", {"url": url})
    return {
        "opened": True,
        "url": result.get("url") or url,
        "title": result.get("title") or "",
        "session_key": result["session_key"],
    }


async def browser_navigate(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"url"})
    url = _http_url(optional_str(params, "url"))
    result = await _browser_dispatch(ctx, "browser.navigate", {"url": url})
    return {
        "navigated": True,
        "url": result.get("url") or url,
        "title": result.get("title") or "",
        "session_key": result["session_key"],
    }


async def browser_back(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, set())
    result = await _browser_dispatch(ctx, "browser.back", {})
    return {"moved": "back", **result}


async def browser_forward(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, set())
    result = await _browser_dispatch(ctx, "browser.forward", {})
    return {"moved": "forward", **result}


async def browser_reload(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, set())
    result = await _browser_dispatch(ctx, "browser.reload", {})
    return {"reloaded": True, **result}


async def browser_read(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, set())
    result = await _browser_dispatch(ctx, "browser.read", {})
    return {
        "url": result.get("url") or "",
        "title": result.get("title") or "",
        "text": result.get("text") or "",
        "session_key": result["session_key"],
    }


async def browser_screenshot(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, set())
    result = await _browser_dispatch(ctx, "browser.screenshot", {})
    title = str(result.get("title") or "").strip()
    label = title or str(result.get("url") or "").strip()
    message = f"已截取 Agent 浏览器{f'：{label}' if label else ''}"
    message_id = await _record_screenshot(
        ctx, source="agent-browser", label=label, content=message, result=result
    )
    return {
        "captured": True,
        **result,
        **({"message_id": message_id} if message_id else {}),
    }


async def browser_click(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"x", "y", "button"})
    result = await _browser_dispatch(
        ctx,
        "browser.click",
        {
            "x": params.get("x"),
            "y": params.get("y"),
            "button": str(params.get("button") or "left"),
        },
    )
    return {"clicked": True, **result}


async def browser_type(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"text"})
    text = require_str(params, "text")
    result = await _browser_dispatch(ctx, "browser.type", {"text": text})
    return {"typed": True, "length": len(text), **result}


async def browser_scroll(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"delta_x", "delta_y"})
    result = await _browser_dispatch(
        ctx,
        "browser.scroll",
        {
            "delta_x": int(params.get("delta_x") or 0),
            "delta_y": int(params.get("delta_y") or 0),
        },
    )
    return {"scrolled": True, **result}


# --- 桌面控制工具 ---

_DESKTOP_ACTIONS = frozenset(
    {"request_share", "click", "type", "key", "scroll", "screenshot", "end_share"}
)


async def desktop_control(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"action", "x", "y", "button", "text", "key", "delta_x", "delta_y"})
    action = str(params.get("action") or "").strip()
    if action not in _DESKTOP_ACTIONS:
        raise ValidationError(
            f"未知的桌面动作：{action or '（空）'}",
            details={"action": action, "allowed": sorted(_DESKTOP_ACTIONS)},
        )
    await _enforce_desktop(ctx)
    hosts = ctx.container.desktop_hosts
    session_key = _session_key(ctx)
    hosts.note_session(session_key, await _runtime_name(ctx))

    if action == "request_share":
        region = await hosts.request_share(session_key)
        return {
            "action": action,
            "shared": True,
            "session_key": session_key,
            "region": region.to_dict(),
        }
    if action == "end_share":
        hosts.end_share(session_key)
        if hosts.is_online():
            # 结束分享的拆除不能反噬结果。
            with contextlib.suppress(Exception):
                await hosts.dispatch("desktop.share.end", session_key, {})
        return {"action": action, "shared": False, "session_key": session_key}
    if action == "screenshot":
        region = hosts.require_share(session_key)
        result = await hosts.dispatch(
            "desktop.screenshot", session_key, {"region": region.to_dict()}
        )
        label = str(region.label or "").strip()
        if not label:
            label = "屏幕" if region.kind == "screen" else "窗口"
        message_id = await _record_screenshot(
            ctx,
            source="desktop-share",
            label=label,
            content=f"已截取分享范围：{label}",
            result=result,
        )
        return {
            "action": action,
            "captured": True,
            **result,
            **({"message_id": message_id} if message_id else {}),
        }

    result = await hosts.session_input(session_key, action, params)
    return {"action": action, "shared": True, "session_key": session_key, **result}


# --- 实时进度 ---


async def report_progress(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"message"})
    message = optional_str(params, "message") or ""
    if not message:
        raise ValidationError("message 不能为空", details={"param": "message"})
    caps = ctx.identity.agent_capabilities or {}
    if not bool(caps.get("report_progress")):
        # 关闭时过滤：不写 kind=progress 消息，也不发额外进度事件。
        return {
            "reported": False,
            "reason": "当前执行 Agent 未开启「实时汇报进度」，本次进度未发送。",
        }
    task_id = await _task_uuid(ctx)
    row = (
        await ctx.container.task_repo.add_messages(
            task_id,
            [
                MessageDraft(
                    role=TaskMessageRole.ASSISTANT.value,
                    kind="progress",
                    content=message,
                    payload={"progress": True},
                )
            ],
        )
    )[0]
    await ctx.container.task_stream.publish(
        task_id,
        "progress",
        {"message": message, "message_id": str(row.id), "run_id": ctx.identity.run_id},
    )
    return {
        "reported": True,
        "message_id": str(row.id),
        "note": "进度已发到当前对话。",
    }


async def _task_uuid(ctx: ToolContext) -> uuid.UUID:
    run_id = getattr(ctx.identity, "run_id", None)
    if not run_id:
        raise ValidationError(
            f"{ctx.tool_name} 必须在 Flux 任务 Run 内调用（当前调用没有关联 Run）"
        )
    run = await ctx.container.run_repo.get(run_id)
    if run is None or run.task_id is None:
        raise ValidationError(
            f"{ctx.tool_name} 找不到当前 Run 归属的任务", details={"run_id": run_id}
        )
    return run.task_id


def _non_negative_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


async def _record_screenshot(
    ctx: ToolContext,
    *,
    source: str,
    label: str,
    content: str,
    result: dict[str, Any],
) -> str | None:
    """截图成功后给当前任务落一条 kind=screenshot 消息，供会话里直接预览。

    只使用 data_url，不写「创作」或独立 artifact 文件。消息落库失败只记 warning：
    截图本身已经成功，不能反过来把结果判成失败。
    """

    data_url = str(result.get("data_url") or "")
    if not data_url:
        return None
    payload: dict[str, Any] = {
        "data_url": data_url,
        "width": _non_negative_int(result.get("width")),
        "height": _non_negative_int(result.get("height")),
        "source": source,
    }
    if label:
        payload["label"] = label
    url = str(result.get("url") or "").strip()
    if url:
        payload["url"] = url
    try:
        task_id = await _task_uuid(ctx)
        row = (
            await ctx.container.task_repo.add_messages(
                task_id,
                [
                    MessageDraft(
                        role=TaskMessageRole.ASSISTANT.value,
                        kind="screenshot",
                        content=content,
                        payload=payload,
                    )
                ],
            )
        )[0]
    except Exception:  # noqa: BLE001 - 截图成功不应因消息落库失败而失败
        logger.warning("截图消息落库失败 source=%s", source, exc_info=True)
        return None
    with contextlib.suppress(Exception):
        await ctx.container.task_stream.publish(
            task_id,
            "screenshot",
            {"message_id": str(row.id), "kind": "screenshot", "source": source},
        )
    return str(row.id)


# --- 工具规格 ---

_BROWSER_CAPABILITY = Capability.BROWSER_OPEN


def capability_tools() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name="browser.open",
            title="在 Agent 浏览器中打开页面",
            description=(
                "在桌面端为当前 Run 打开的独立 Agent 浏览器会话中打开 http/https 页面。"
                "不会操作用户当前的工作台页面，也不会控制系统浏览器。"
                "需要用户为该执行 Agent 打开「操作内置浏览器」且电脑桌面端在线。"
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "要打开的 http/https 地址"}
                },
                "required": ["url"],
                "additionalProperties": False,
            },
            capability=_BROWSER_CAPABILITY,
            handler=browser_open,
        ),
        ToolSpec(
            name="browser.navigate",
            title="Agent 浏览器跳转",
            description="让当前 Run 的 Agent 浏览器跳到另一个 http/https 地址。",
            input_schema={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
                "additionalProperties": False,
            },
            capability=_BROWSER_CAPABILITY,
            handler=browser_navigate,
        ),
        ToolSpec(
            name="browser.back",
            title="Agent 浏览器后退",
            description="在当前 Run 的 Agent 浏览器中后退一页。",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            capability=_BROWSER_CAPABILITY,
            handler=browser_back,
        ),
        ToolSpec(
            name="browser.forward",
            title="Agent 浏览器前进",
            description="在当前 Run 的 Agent 浏览器中前进一页。",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            capability=_BROWSER_CAPABILITY,
            handler=browser_forward,
        ),
        ToolSpec(
            name="browser.reload",
            title="Agent 浏览器刷新",
            description="刷新当前 Run 的 Agent 浏览器页面。",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            capability=_BROWSER_CAPABILITY,
            handler=browser_reload,
        ),
        ToolSpec(
            name="browser.read",
            title="读取 Agent 浏览器页面",
            description=("读取 Agent 浏览器当前的 url、标题与可见文本（只读，不做任意脚本执行）。"),
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            capability=_BROWSER_CAPABILITY,
            handler=browser_read,
        ),
        ToolSpec(
            name="browser.screenshot",
            title="截取 Agent 浏览器",
            description="截取当前 Run 的 Agent 浏览器页面，返回宽高与图片元数据。",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            capability=_BROWSER_CAPABILITY,
            handler=browser_screenshot,
        ),
        ToolSpec(
            name="browser.click",
            title="点击 Agent 浏览器",
            description="在当前 Run 的 Agent 浏览器页面坐标处点击（坐标相对页面内容）。",
            input_schema={
                "type": "object",
                "properties": {
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                },
                "required": ["x", "y"],
                "additionalProperties": False,
            },
            capability=_BROWSER_CAPABILITY,
            handler=browser_click,
        ),
        ToolSpec(
            name="browser.type",
            title="在 Agent 浏览器输入",
            description="向当前 Run 的 Agent 浏览器焦点处输入文本。",
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            capability=_BROWSER_CAPABILITY,
            handler=browser_type,
        ),
        ToolSpec(
            name="browser.scroll",
            title="滚动 Agent 浏览器",
            description="在当前 Run 的 Agent 浏览器中滚动页面。",
            input_schema={
                "type": "object",
                "properties": {
                    "delta_x": {"type": "number"},
                    "delta_y": {"type": "number"},
                },
                "additionalProperties": False,
            },
            capability=_BROWSER_CAPABILITY,
            handler=browser_scroll,
        ),
        ToolSpec(
            name="desktop.control",
            title="操作桌面",
            description=(
                "操作本机桌面，但只能操作**用户用系统选择器明确分享**的窗口或屏幕范围。"
                "action=request_share 先请求分享；之后 click/type/key/scroll/screenshot 才可用。"
                "没有分享、分享已结束、电脑不在线都会被中文拒绝。"
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": sorted(_DESKTOP_ACTIONS),
                    },
                    "x": {"type": "number", "description": "相对分享范围的横坐标"},
                    "y": {"type": "number", "description": "相对分享范围的纵坐标"},
                    "button": {"type": "string", "enum": ["left", "right", "middle"]},
                    "text": {"type": "string"},
                    "key": {"type": "string"},
                    "delta_x": {"type": "number"},
                    "delta_y": {"type": "number"},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
            capability=Capability.DEVICE_COMMAND,
            handler=desktop_control,
        ),
        ToolSpec(
            name="progress.report",
            title="实时汇报进度",
            description=(
                "运行过程中给用户一条额外进度说明。只有当前执行 Agent 打开「实时汇报进度」时"
                "才会真正发送；关闭时静默过滤（仍会返回未发送的原因）。"
            ),
            input_schema={
                "type": "object",
                "properties": {"message": {"type": "string", "description": "一句话进度说明"}},
                "required": ["message"],
                "additionalProperties": False,
            },
            capability=Capability.FILE_READ,
            handler=report_progress,
        ),
    )


__all__ = [
    "browser_back",
    "browser_click",
    "browser_forward",
    "browser_navigate",
    "browser_open",
    "browser_read",
    "browser_reload",
    "browser_screenshot",
    "browser_scroll",
    "browser_type",
    "capability_tools",
    "desktop_control",
    "report_progress",
]
