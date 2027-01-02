"""Google Antigravity via its official Python SDK (full permission modes + MCP)."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlsplit

from flux.core.agent_runtime.sdk_workers.tool_events import activity
from flux.errors import ConfigurationError

SDK_MODULE = "google.antigravity"
SDK_REQUIREMENT = "google-antigravity==0.1.24"


async def run(
    request: dict[str, Any], emit: Callable[[str, dict[str, Any]], Awaitable[None]]
) -> dict[str, str]:
    mode = str(request.get("permission_mode") or "normal").strip().lower()
    is_plan = mode == "plan"

    channel = request.get("channel")
    model = (request.get("model") or os.environ.get("FLUX_ANTIGRAVITY_MODEL", "")).strip()
    if channel is not None:
        base_url = channel.get("base_url", "")
        api_key = channel.get("api_key", "")
        try:
            parsed = urlsplit(base_url)
        except ValueError:
            raise ConfigurationError("Antigravity SDK 的 API Base URL 无效") from None
        if (
            channel.get("provider") != "gemini"
            or not model
            or not api_key
            or parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ConfigurationError("Antigravity SDK 密钥通道需要 Gemini 协议、模型、地址和密钥")
    else:
        api_key = (
            os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
        )
        base_url = os.environ.get(
            "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com"
        ).strip()
        if not api_key:
            raise ConfigurationError(
                "Antigravity SDK 需要配置 GEMINI_API_KEY 或选择密钥库中的 Gemini API 模型"
            )
        model = model or "gemini-2.5-pro"

    try:
        from google.antigravity import (
            Agent,
            GeminiAPIEndpoint,
            LocalAgentConfig,
            ModelTarget,
            types,
        )
        from google.antigravity.hooks import policy
    except ImportError:
        raise ConfigurationError(f"工作节点需要安装 {SDK_REQUIREMENT}") from None

    cwd = str(request.get("cwd") or "").strip()
    mcp_url = str(request.get("mcp_url") or "").strip()
    mcp_token = str(request.get("mcp_token") or "").strip()
    mcp_servers: list[Any] = []
    if not is_plan and mcp_url:
        headers = {"Authorization": f"Bearer {mcp_token}"} if mcp_token else {}
        mcp_servers.append(types.McpStreamableHttpServer(name="flux", url=mcp_url, headers=headers))

    try:
        with TemporaryDirectory(prefix="flux-antigravity-sdk-") as profile:
            workspaces = [profile] if is_plan or not cwd else [cwd]
            capabilities = (
                types.CapabilitiesConfig(enabled_tools=[], enable_subagents=False)
                if is_plan
                else types.CapabilitiesConfig(enable_subagents=False)
            )
            policies = [policy.deny("*")]
            if not is_plan:
                policies.extend(policy.allow(tool) for tool in types.BuiltinTools.read_only())
                for server in mcp_servers:
                    policies.extend(policy.allow(server))
            config = LocalAgentConfig(
                model=ModelTarget(
                    name=model.removeprefix("models/"),
                    endpoint=GeminiAPIEndpoint(base_url=base_url, api_key=api_key),
                ),
                api_key=api_key,
                vertex=False,
                capabilities=capabilities,
                policies=policies,
                workspaces=workspaces,
                save_dir=str(Path(profile) / "sessions"),
                app_data_dir=str(Path(profile) / "app"),
                mcp_servers=mcp_servers,
                subagents=[],
                tools=[],
                skills_paths=[],
            )
            async with Agent(config) as agent:
                response = await agent.chat(request["instruction"])
                chunks: list[str] = []
                try:
                    async for chunk in response.chunks:
                        if isinstance(chunk, types.Text) and chunk.text:
                            chunks.append(chunk.text)
                            await emit("message", {"delta": chunk.text})
                        elif isinstance(chunk, getattr(types, "ToolCall", ())) and (
                            chunk.id or chunk.step_id
                        ):
                            await emit(
                                *activity(
                                    chunk.id or chunk.step_id,
                                    str(getattr(chunk.name, "value", chunk.name)),
                                    chunk.args,
                                )
                            )
                        elif isinstance(chunk, getattr(types, "ToolResult", ())) and (
                            chunk.id or chunk.step_id
                        ):
                            await emit(
                                *activity(
                                    chunk.id or chunk.step_id,
                                    str(getattr(chunk.name, "value", chunk.name)),
                                    failed=bool(chunk.error or chunk.exception),
                                )
                            )
                        elif isinstance(chunk, types.Thought) and chunk.text:
                            await emit("thinking", {"delta": chunk.text})
                except asyncio.CancelledError:
                    with suppress(Exception):
                        await response.cancel()
                    raise
                if response.stop_reason != types.StopReason.UNSPECIFIED:
                    raise ConfigurationError("Antigravity SDK 本轮因额度或执行上限中止")
                text = await response.text() or "".join(chunks)
    except ConfigurationError:
        raise
    except Exception:
        raise ConfigurationError("Antigravity SDK 运行失败，请核对 Gemini 凭据和模型") from None

    if not text:
        raise ConfigurationError("Antigravity SDK 未返回正文")
    return {"session_id": "", "text": text}
