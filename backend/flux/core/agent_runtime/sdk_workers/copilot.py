"""GitHub Copilot via the official v2 Python SDK and its in-process runtime."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from contextlib import suppress
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlsplit

from flux.core.agent_runtime.sdk_workers.tool_events import activity
from flux.errors import ConfigurationError

SDK_MODULE = "copilot"
SDK_REQUIREMENT = "microsoft-copilot-sdk==2.0.8"

_PROVIDERS = {
    "deepseek": "openai",
    "openai": "openai",
    "openai_compatible": "openai",
    "anthropic": "anthropic",
}


def _model_settings(
    channel: dict[str, Any] | None, model: str
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    if channel is None:
        token = os.environ.get("FLUX_COPILOT_GITHUB_TOKEN", "").strip()
        if not token:
            raise ConfigurationError("Copilot SDK 需要工作节点配置 GitHub 授权或选择密钥库模型")
        return model or "auto", {"token": token, "fetch_managed_settings": True}, {}

    raw_provider = str(channel.get("provider") or "").strip().lower()
    openai_url = str(channel.get("base_url") or "").strip()
    ac_url = str(channel.get("anthropic_base_url") or "").strip()
    use_ac = (raw_provider == "anthropic" and not openai_url) or (not openai_url and bool(ac_url))
    provider = "anthropic" if use_ac else _PROVIDERS.get(raw_provider)
    base_url = (ac_url or openai_url) if use_ac else openai_url
    api_key = channel.get("api_key", "")
    try:
        parsed = urlsplit(base_url)
    except ValueError:
        raise ConfigurationError("Copilot SDK 的 API Base URL 无效") from None
    if (
        not provider
        or not model
        or not api_key
        or parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ConfigurationError("Copilot SDK 密钥通道缺少受支持的协议、模型、地址或密钥")

    selected = {"name": "flux-vault", "type": provider, "base_url": base_url, "api_key": api_key}
    if provider == "openai":
        wire_api = channel.get("wire_api") or "completions"
        if wire_api == "chat":
            wire_api = "completions"
        if wire_api not in {"completions", "responses"}:
            raise ConfigurationError("Copilot SDK 的 OpenAI 接口格式无效")
        selected["wire_api"] = wire_api
    inference = {"default_provider": "flux-vault", "providers": [selected]}
    return model, {"capi": {"enabled": False}}, inference


async def run(
    request: dict[str, Any], emit: Callable[[str, dict[str, Any]], Awaitable[None]]
) -> dict[str, str]:
    mode = str(request.get("permission_mode") or "normal").strip().lower()
    is_plan = mode == "plan"

    model, github, inference = _model_settings(request.get("channel"), request.get("model") or "")
    try:
        from copilot import CopilotClient, RuntimeConnection
        from copilot.rpc import PermissionDecisionReject
        from copilot.session_events import (
            AssistantMessageData,
            AssistantMessageDeltaData,
            AssistantReasoningDeltaData,
            SessionErrorData,
            ToolExecutionCompleteData,
            ToolExecutionStartData,
        )
    except ImportError:
        raise ConfigurationError(f"工作节点需要安装 {SDK_REQUIREMENT}") from None

    def deny_tool(_request: Any, _invocation: Any) -> PermissionDecisionReject:
        return PermissionDecisionReject(feedback="Flux 计划模式未开放原生工具")

    cwd = str(request.get("cwd") or "").strip()
    mcp_url = str(request.get("mcp_url") or "").strip()
    mcp_token = str(request.get("mcp_token") or "").strip()
    mcp_servers: dict[str, Any] = {}
    if not is_plan and mcp_url:
        headers = {"Authorization": f"Bearer {mcp_token}"} if mcp_token else {}
        mcp_servers["flux"] = {"type": "http", "url": mcp_url, "headers": headers}

    # Per-turn state keeps encryption keys, saved instructions, and old CLI sessions
    # out of other task/identity runs. Flux supplies the transcript for each new turn.
    try:
        with TemporaryDirectory(prefix="flux-copilot-sdk-") as profile:
            work_dir = profile if (is_plan or not cwd) else cwd
            session_kwargs: dict[str, Any] = {
                "model": model,
                "working_directory": work_dir,
                "config_directory": profile,
                "enable_config_discovery": False,
                "git": {"enable_host_git_operations": not is_plan},
                "hooks": {"enable_repository_hooks": False, "enable_host_hooks": False},
                "skills": {"enabled": False},
                "extensions": {"enabled": False},
                "mcp": {"servers": mcp_servers},
                "events": {"streaming": True},
                "github": github,
                "inference": inference,
            }
            if is_plan:
                session_kwargs["permissions"] = {"mode": "manual", "on_request": deny_tool}
                session_kwargs["tools"] = {"available_tools": []}
            else:
                session_kwargs["tools"] = {"available_tools": ["mcp:*"] if mcp_servers else []}
                session_kwargs["permissions"] = {
                    "mode": "auto" if mode in {"full", "unattended"} else "manual"
                }
            async with (
                CopilotClient(
                    mode="empty",
                    runtime=RuntimeConnection.for_inprocess(base_directory=profile),
                    github={"use_logged_in_user": False},
                ) as client,
                await client.create_session(**session_kwargs) as session,
            ):
                queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()
                names: dict[str, str] = {}
                chunks: list[str] = []
                failed = False

                def receive(event: Any) -> None:
                    nonlocal failed
                    if event.agent_id:
                        return
                    data = event.data
                    if isinstance(data, AssistantMessageDeltaData) and data.delta_content:
                        chunks.append(data.delta_content)
                        queue.put_nowait(("message", {"delta": data.delta_content}))
                    elif isinstance(data, AssistantReasoningDeltaData) and data.delta_content:
                        queue.put_nowait(("thinking", {"delta": data.delta_content}))
                    elif isinstance(data, ToolExecutionStartData):
                        names[data.tool_call_id] = data.tool_name
                        queue.put_nowait(
                            activity(data.tool_call_id, data.tool_name, data.arguments)
                        )
                    elif isinstance(data, ToolExecutionCompleteData):
                        name = names.pop(data.tool_call_id, "tool")
                        queue.put_nowait(activity(data.tool_call_id, name, failed=not data.success))
                    elif isinstance(data, SessionErrorData):
                        failed = True

                async def stream() -> None:
                    while (item := await queue.get()) is not None:
                        await emit(*item)

                unsubscribe = session.on(receive)
                emitter = asyncio.create_task(stream())
                try:
                    # 计划模式锁定 SDK 的只读 agent；其他权限模式交给 SDK 默认（可写）agent，
                    # 由 Flux 的 permissions 决定是否自动放行工具。
                    turn: dict[str, Any] = {"timeout": 1800.0}
                    if is_plan:
                        turn["agent_mode"] = "plan"
                    result = await session.send_and_wait(request["instruction"], **turn)
                    queue.put_nowait(None)
                    await emitter
                except asyncio.CancelledError:
                    with suppress(Exception):
                        await session.abort()
                    raise
                finally:
                    unsubscribe()
                    if not emitter.done():
                        emitter.cancel()
                        with suppress(asyncio.CancelledError):
                            await emitter
                if failed:
                    raise ConfigurationError("Copilot SDK 上游请求失败")
                if result is not None and isinstance(result.data, AssistantMessageData):
                    text = result.data.content or "".join(chunks)
                else:
                    text = "".join(chunks)
    except ConfigurationError:
        raise
    except Exception:
        raise ConfigurationError("Copilot SDK 运行失败，请核对授权、模型和工作节点运行时") from None

    if not text:
        raise ConfigurationError("Copilot SDK 未返回正文")
    return {"session_id": "", "text": text}
