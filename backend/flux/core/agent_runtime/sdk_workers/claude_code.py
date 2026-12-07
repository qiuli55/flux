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

from flux.errors import ConfigurationError

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]
_SESSION_FILE = "flux-sdk-session"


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


def _settings(request: dict[str, Any]) -> tuple[str, str, str, str, Path]:
    if request.get("permission_mode") != "plan":
        raise ConfigurationError("Claude Agent SDK 当前仅支持只读规划模式")
    channel = request.get("channel")
    ac_url = (
        str(channel.get("anthropic_base_url") or "").strip() if isinstance(channel, dict) else ""
    )
    if not isinstance(channel, dict) or (channel.get("provider") != "anthropic" and not ac_url):
        raise ConfigurationError(
            "Claude Agent SDK 需要选择 Anthropic 密钥或配置了 AC 格式端点的密钥"
        )
    api_key = _required_text(channel.get("api_key"), "所选 Anthropic 密钥不可用")
    endpoint = _required_text(ac_url or channel.get("base_url"), "所选 Anthropic 接口地址不可用")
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
    instruction = _required_text(request.get("instruction"), "缺少规划指令", strip=False)
    model = _required_text(request.get("model"), "请为所选 Anthropic 密钥指定模型")
    state_dir = request.get("state_dir")
    if not isinstance(state_dir, str) or not Path(state_dir).is_absolute():
        raise ConfigurationError("Claude Agent SDK 缺少隔离会话目录")
    directory = Path(state_dir) / "claude"
    return instruction, model, api_key, endpoint.rstrip("/"), directory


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


async def run(request: dict[str, Any], emit: Emit) -> dict[str, Any]:
    """Run one planning turn and return its final text and scoped session ID."""

    instruction, model, api_key, endpoint, directory = _settings(request)
    try:
        from claude_agent_sdk import (
            AssistantMessage,
            ClaudeAgentOptions,
            ClaudeSDKClient,
            PermissionResultDeny,
            ResultMessage,
            TextBlock,
        )
        from claude_agent_sdk.types import StreamEvent
    except ImportError:
        raise ConfigurationError("当前节点缺少 Claude Agent SDK，请安装配置的依赖版本") from None

    async def deny_tool(_name: str, _input: dict[str, Any], _context: Any) -> Any:
        return PermissionResultDeny(message="Flux 的当前只读规划通道不执行工具。")

    chunks: list[str] = []
    completed: ResultMessage | None = None
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        session = _resume_session(directory, request.get("session_id"))
        options = ClaudeAgentOptions(
            # No built-ins, MCP servers, filesystem settings, or user/workspace hooks.
            tools=[],
            mcp_servers={},
            strict_mcp_config=True,
            setting_sources=[],
            can_use_tool=deny_tool,
            permission_mode="plan",
            include_partial_messages=True,
            # Prevent SDK-side slash commands and @path file expansion.
            verbatim_prompts=True,
            cwd=request.get("cwd") or None,
            model=model,
            resume=session,
            env={
                "ANTHROPIC_API_KEY": api_key,
                "ANTHROPIC_BASE_URL": endpoint,
                "ANTHROPIC_AUTH_TOKEN": "",
                "CLAUDE_CODE_OAUTH_TOKEN": "",
                "CLAUDE_CONFIG_DIR": str(directory),
                "DISABLE_TELEMETRY": "1",
                "DISABLE_ERROR_REPORTING": "1",
            },
            stderr=lambda _line: None,
        )
        async with ClaudeSDKClient(options=options) as client:
            try:
                await client.query(_prompt(instruction))
                streamed_message = False
                async for message in client.receive_response():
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
                        if not streamed_message:
                            for block in message.content:
                                if isinstance(block, TextBlock) and block.text:
                                    chunks.append(block.text)
                                    await emit("message", {"delta": block.text})
                        streamed_message = False
                    elif isinstance(message, ResultMessage):
                        completed = message
                        break
            except asyncio.CancelledError:
                # The outer process supervisor still owns cancellation.
                with suppress(Exception):
                    await asyncio.wait_for(client.interrupt(), timeout=1.0)
                raise
        if (
            completed is None
            or completed.is_error
            or completed.subtype != "success"
            or completed.terminal_reason in {"aborted_streaming", "aborted_tools"}
        ):
            raise ConfigurationError("Claude Agent SDK 未返回成功终态")
        session = _session_id(completed.session_id)
        if not session:
            raise ConfigurationError("Claude Agent SDK 未返回有效会话标识")
        _remember_session(directory, session)
    except ConfigurationError:
        raise
    except Exception:
        # Provider exceptions can include endpoint or credential details.
        raise ConfigurationError(
            "Claude Agent SDK 执行失败，请检查节点依赖和所选密钥通道"
        ) from None

    text = completed.result or "".join(chunks)
    if text and not chunks:
        await emit("message", {"delta": text})
    return {"session_id": session, "text": text}
