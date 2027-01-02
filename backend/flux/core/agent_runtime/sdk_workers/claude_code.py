"""Text-only planning turns through the official Anthropic Claude Agent SDK.

This runs inside the Flux-managed SDK worker process. The supervisor supplies a
private state directory scoped to the task and selected credential, and owns
the lifetime of the worker and its SDK-managed subprocesses.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from flux.core.agent_runtime.sdk_workers.tool_events import activity
from flux.errors import AIOSError, ConfigurationError

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]
ApprovalRequester = Callable[[dict[str, Any]], Awaitable[tuple[bool, str]]]
_SESSION_FILE = "flux-sdk-session"
_SUPPORTED_MODES = frozenset({"plan", "normal", "full", "unattended"})
_PLAN_DISALLOWED_TOOLS = ("Bash", "Edit", "Write", "MultiEdit", "NotebookEdit")
_EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
_SHELL_TOOLS = frozenset({"Bash", "PowerShell"})


def _session_id(value: object) -> str:
    if not isinstance(value, str):
        return ""
    try:
        return str(UUID(value))
    except ValueError:
        return ""


def _resume_session(directory: Path, value: object) -> str | None:
    session = _session_id(value)
    if not session:
        return None
    marker = directory / _SESSION_FILE
    try:
        return session if marker.read_text(encoding="ascii").strip() == session else None
    except FileNotFoundError:
        # A pre-migration CLI session has no marker in the SDK scope.
        return None


def _remember_session(directory: Path, session: str) -> None:
    fd, path = tempfile.mkstemp(dir=directory, prefix="session-")
    temporary = Path(path)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as file:
            file.write(session)
        temporary.replace(directory / _SESSION_FILE)
    finally:
        temporary.unlink(missing_ok=True)


def _required_text(value: object, message: str, *, strip: bool = True) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ConfigurationError(message)
    return value.strip() if strip else value


def _build_mcp_servers(mcp: dict[str, Any]) -> dict[str, Any]:
    servers: dict[str, Any] = {}
    flux_mcp = mcp.get("flux") if isinstance(mcp, dict) else None
    if isinstance(flux_mcp, dict) and flux_mcp.get("url"):
        servers["flux"] = {
            "type": "http",
            "url": str(flux_mcp["url"]),
            "headers": dict(flux_mcp.get("headers") or {}),
        }
    custom = mcp.get("custom") if isinstance(mcp, dict) else None
    if isinstance(custom, dict):
        for name, spec in custom.items():
            if isinstance(spec, dict) and spec.get("url"):
                servers[str(name)] = {
                    "type": "http",
                    "url": str(spec["url"]),
                    "headers": dict(spec.get("headers") or {}),
                }
    return servers


def _settings(request: dict[str, Any]) -> tuple[str, str, str, str, str, Path, str]:
    """解析本轮请求：返回 (模式, 指令, 模型, API Key, AC 端点, 隔离目录, 订阅令牌)。

    账号来源与 CliRuntime 对齐：
    - `claude_subscription`：密钥库里的 Claude 订阅账号，用 OAuth 令牌（不是 API Key）；
    - `channel` 为空：Flux 原生 Claude 账号，令牌由宿主注入 `CLAUDE_CODE_OAUTH_TOKEN`；
    - 其他通道：Anthropic / AC 格式端点的密钥库密钥。
    """
    mode = str(request.get("permission_mode") or "normal").strip().lower()
    if mode not in _SUPPORTED_MODES:
        raise ConfigurationError(f"Claude Agent SDK 不支持的权限模式：{mode}")
    channel = request.get("channel")
    api_key = ""
    endpoint = ""
    oauth_token = ""
    if channel is not None:
        if not isinstance(channel, dict):
            raise ConfigurationError("Claude Agent SDK 的模型通道格式无效")
        provider = str(channel.get("provider") or "").strip().lower()
        if provider == "claude_subscription":
            oauth_token = _required_text(channel.get("api_key"), "所选 Claude 订阅需要重新登录")
        else:
            ac_url = str(channel.get("anthropic_base_url") or "").strip()
            if provider != "anthropic" and not ac_url:
                raise ConfigurationError(
                    "Claude Agent SDK 需要选择 Anthropic 密钥或配置了 AC 格式端点的密钥"
                )
            api_key = _required_text(channel.get("api_key"), "所选 Anthropic 密钥不可用")
            endpoint = _required_text(
                ac_url or channel.get("base_url"), "所选 Anthropic 接口地址不可用"
            )
            try:
                parsed = urlsplit(endpoint)
                valid_endpoint = (
                    parsed.scheme in {"http", "https"}
                    and parsed.hostname is not None
                    and parsed.username is None
                    and parsed.password is None
                    and not parsed.query
                    and not parsed.fragment
                )
                # Reading port also validates malformed/out-of-range values.
                _ = parsed.port
            except ValueError:
                valid_endpoint = False
            if not valid_endpoint:
                raise ConfigurationError("所选 Anthropic 接口地址不可用")
            endpoint = endpoint.rstrip("/")
    else:
        oauth_token = (os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or "").strip()
        if not oauth_token:
            raise ConfigurationError(
                "Claude Code 需要选择 Anthropic / AC 密钥，或先在 Flux 完成 Claude 订阅登录"
            )
    instruction = _required_text(request.get("instruction"), "缺少规划指令", strip=False)
    model = _required_text(request.get("model"), "请为所选 Anthropic 密钥指定模型")
    state_dir = request.get("state_dir")
    if not isinstance(state_dir, str) or not Path(state_dir).is_absolute():
        raise ConfigurationError("Claude Agent SDK 缺少隔离会话目录")
    directory = Path(state_dir) / "claude"
    return mode, instruction, model, api_key, endpoint, directory, oauth_token


async def _prompt(instruction: str) -> AsyncIterator[dict[str, Any]]:
    # SDK requires streamed input when registering can_use_tool.
    yield {
        "type": "user",
        "message": {"role": "user", "content": instruction},
        "parent_tool_use_id": None,
    }


def _stream_delta(event: dict[str, Any]) -> tuple[str, str] | None:
    delta = event.get("delta")
    if event.get("type") != "content_block_delta" or not isinstance(delta, dict):
        return None
    kind = delta.get("type")
    if kind == "text_delta" and isinstance(text := delta.get("text"), str) and text:
        return "message", text
    if kind == "thinking_delta" and isinstance(thought := delta.get("thinking"), str) and thought:
        return "thinking", thought
    return None


def _result_error_text(result: Any) -> str:
    """提取失败结果的真实原因：errors[] → result 正文 → HTTP 状态 → 子类型。"""
    errors = getattr(result, "errors", None)
    if isinstance(errors, list):
        text = "；".join(item.strip() for item in errors if isinstance(item, str) and item.strip())
        if text:
            return text[:300]
    raw = getattr(result, "result", None)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()[:300]
    status = getattr(result, "api_error_status", None)
    if isinstance(status, int) and status:
        return f"上游 API 返回 HTTP {status}"
    subtype = str(getattr(result, "subtype", "") or "").strip()
    if subtype and subtype != "success":
        return f"结果子类型 {subtype}"
    return "上游未给出原因"


def _retry_failure(message: Any) -> str:
    """识别 Claude CLI 的 `api_retry` 系统消息里不可恢复的失败。

    CLI 对 401 这类鉴权失败仍会做最多 10 次指数退避重试（实测可达数分钟）；
    等它最终给出 ResultMessage 时，宿主往往已经先撞上 600s 空闲超时。鉴权、
    请求格式、模型不存在这几类重试不会恢复，必须在第一次出现时就上报。
    """
    if getattr(message, "subtype", None) != "api_retry":
        return ""
    data = getattr(message, "data", None)
    if not isinstance(data, dict):
        return ""
    status = data.get("error_status")
    reason = str(data.get("error") or "").strip()
    if status not in {400, 401, 403, 404} and reason != "authentication_failed":
        return ""
    attempt = data.get("attempt")
    total = data.get("max_retries")
    progress = f"（第 {attempt}/{total} 次尝试）" if attempt and total else ""
    detail = f"HTTP {status}" if status else "鉴权失败"
    if reason:
        detail += f" {reason}"
    return f"Claude 上游请求失败：{detail}，重试不会恢复{progress}"


async def run(
    request: dict[str, Any],
    emit: Emit,
    *,
    request_approval: ApprovalRequester | None = None,
) -> dict[str, Any]:
    """Run one turn through Claude Agent SDK with Flux MCP and approval gating."""

    mode, instruction, model, api_key, endpoint, directory, oauth_token = _settings(request)
    try:
        from claude_agent_sdk import (
            AssistantMessage,
            ClaudeAgentOptions,
            ClaudeSDKClient,
            ClaudeSDKError,
            PermissionResultAllow,
            PermissionResultDeny,
            ResultMessage,
            SystemMessage,
            TextBlock,
            UserMessage,
        )
        from claude_agent_sdk.types import StreamEvent
    except ImportError:
        raise ConfigurationError("当前节点缺少 Claude Agent SDK，请安装配置的依赖版本") from None

    async def can_use_tool(name: str, tool_input: dict[str, Any], _context: Any) -> Any:
        # Flux MCP 工具由 Flux 服务端令牌作用域与模式白名单裁决，此处放行。
        if name.startswith("mcp__flux__"):
            return PermissionResultAllow(updated_input=tool_input)
        if mode == "plan" or request_approval is None:
            return PermissionResultDeny(message="Flux 只读计划模式禁止执行写盘或命令。")
        if name in _SHELL_TOOLS:
            payload = {
                "kind": "command",
                "tool": name,
                "command": str(tool_input.get("command") or ""),
            }
        elif name in _EDIT_TOOLS:
            payload = {
                "kind": "edit",
                "tool": name,
                "path": str(tool_input.get("file_path") or tool_input.get("path") or ""),
            }
        else:
            payload = {"kind": "tool", "tool": name, "summary": f"调用工具 {name}"}
        allow, reason = await request_approval(payload)
        if allow:
            return PermissionResultAllow(updated_input=tool_input)
        return PermissionResultDeny(message=reason or "审批未通过")

    mcp_servers = _build_mcp_servers(request.get("mcp") or {})
    sdk_permission_mode = (
        "plan"
        if mode == "plan"
        else ("acceptEdits" if mode in {"full", "unattended"} else "default")
    )

    chunks: list[str] = []
    completed: ResultMessage | None = None
    claude_env: dict[str, str] = {
        "CLAUDE_CONFIG_DIR": str(directory),
        "DISABLE_TELEMETRY": "1",
        "DISABLE_ERROR_REPORTING": "1",
        # SDK 会把 options.env 合并进继承环境：两条通道的凭据都显式置空，
        # 再由本次选择填回，避免父进程里残留的另一条通道盖过所选密钥。
        "ANTHROPIC_API_KEY": "",
        "ANTHROPIC_AUTH_TOKEN": "",
        "ANTHROPIC_BASE_URL": "",
        "CLAUDE_CODE_OAUTH_TOKEN": "",
    }
    if oauth_token:
        claude_env["CLAUDE_CODE_OAUTH_TOKEN"] = oauth_token
    else:
        claude_env["ANTHROPIC_API_KEY"] = api_key
        claude_env["ANTHROPIC_BASE_URL"] = endpoint
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        session = _resume_session(directory, request.get("session_id"))
        option_kwargs: dict[str, Any] = {
            "mcp_servers": mcp_servers,
            "strict_mcp_config": not bool(mcp_servers),
            "setting_sources": [],
            "can_use_tool": can_use_tool,
            "permission_mode": sdk_permission_mode,
            "include_partial_messages": True,
            "verbatim_prompts": True,
            "cwd": request.get("cwd") or None,
            "model": model,
            "resume": session,
            "env": claude_env,
            "stderr": lambda _line: None,
        }
        if mode == "plan":
            option_kwargs["disallowed_tools"] = list(_PLAN_DISALLOWED_TOOLS)
        options = ClaudeAgentOptions(**option_kwargs)
        async with ClaudeSDKClient(options=options) as client:
            try:
                await client.query(_prompt(instruction))
                streamed_message = False
                tools: dict[str, str] = {}
                async for message in client.receive_response():
                    if isinstance(message, SystemMessage):
                        failure = _retry_failure(message)
                        if failure:
                            raise ConfigurationError(failure)
                        if getattr(message, "subtype", None) == "api_retry":
                            # 可恢复重试期间也要刷新宿主的空闲计时，别把正常退避当成卡死
                            await emit("progress", {"delta": "上游暂时不可用，Claude 正在重试"})
                        continue
                    if isinstance(message, StreamEvent) and message.parent_tool_use_id is None:
                        projected = _stream_delta(message.event)
                        if projected is None:
                            continue
                        kind, delta = projected
                        if kind == "message":
                            streamed_message = True
                            chunks.append(delta)
                        await emit(kind, {"delta": delta})
                    elif (
                        isinstance(message, AssistantMessage) and message.parent_tool_use_id is None
                    ):
                        for block in message.content:
                            if not streamed_message and isinstance(block, TextBlock) and block.text:
                                chunks.append(block.text)
                                await emit("message", {"delta": block.text})
                            elif getattr(block, "type", None) == "tool_use" or hasattr(
                                block, "name"
                            ):
                                tool_name = str(getattr(block, "name", "") or "")
                                if tool_name:
                                    call_id = str(getattr(block, "id", "") or "")
                                    if call_id:
                                        tools[call_id] = tool_name
                                    await emit(
                                        "tool_call",
                                        {
                                            **activity(
                                                call_id, tool_name, getattr(block, "input", None)
                                            )[1],
                                            "input": str(getattr(block, "input", "") or "")[:600],
                                        },
                                    )
                        streamed_message = False
                    elif isinstance(message, UserMessage) and not message.parent_tool_use_id:
                        if isinstance(message.content, list):
                            for block in message.content:
                                tool_id = getattr(block, "tool_use_id", None)
                                if tool_id in tools:
                                    await emit(
                                        *activity(
                                            tool_id,
                                            tools.pop(tool_id),
                                            failed=bool(getattr(block, "is_error", False)),
                                        )
                                    )
                    elif isinstance(message, ResultMessage):
                        usage = getattr(message, "usage", None)
                        if isinstance(usage, dict):
                            await emit(
                                "usage",
                                {
                                    "input_tokens": int(usage.get("input_tokens") or 0),
                                    "output_tokens": int(usage.get("output_tokens") or 0),
                                    "cache_read_tokens": int(
                                        usage.get("cache_read_input_tokens") or 0
                                    ),
                                },
                            )
                        completed = message
                        break
            except asyncio.CancelledError:
                # The outer process supervisor still owns cancellation.
                with suppress(Exception):
                    await asyncio.wait_for(client.interrupt(), timeout=1.0)
                raise
        if completed is None:
            raise ConfigurationError("Claude Agent SDK 未返回结果终态")
        if (
            completed.is_error
            or completed.subtype != "success"
            or completed.terminal_reason in {"aborted_streaming", "aborted_tools"}
        ):
            raise ConfigurationError(f"Claude Agent SDK 本轮失败：{_result_error_text(completed)}")
        session = _session_id(completed.session_id)
        if not session:
            raise ConfigurationError("Claude Agent SDK 未返回有效会话标识")
        _remember_session(directory, session)
    except AIOSError:
        # ConfigurationError / ProviderAuthError 等已经是可读结论，不能再被下面的通用文案覆盖。
        raise
    except ClaudeSDKError as exc:
        # ResultError / ProcessError 的 message 里带着 CLI 报的根因（401、未登录、模型不存在）；
        # 只把它压成单行，具体原因仍然可见。
        detail = " ".join(str(exc).split())[:300]
        raise ConfigurationError(
            f"Claude Agent SDK 执行失败：{detail}"
            if detail
            else "Claude Agent SDK 执行失败，请检查节点依赖和所选密钥通道"
        ) from None
    except Exception:
        # Unknown SDK exceptions can include endpoint or credential details.
        raise ConfigurationError(
            "Claude Agent SDK 执行失败，请检查节点依赖和所选密钥通道"
        ) from None

    text = completed.result or "".join(chunks)
    if text and not chunks:
        await emit("message", {"delta": text})
    return {"session_id": session, "text": text}
