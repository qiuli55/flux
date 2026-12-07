"""Cursor's official Python SDK adapter for isolated text-only planning."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]
_LOCAL_AGENT = re.compile(
    r"agent-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
    re.IGNORECASE,
)


def _workspace(state_dir: str) -> Path:
    state = Path(state_dir)
    if not state.is_absolute() or not state.is_dir() or state.is_symlink():
        raise ValueError("Cursor SDK 缺少隔离的会话目录")
    workspace = state / "cursor-plan"
    workspace.mkdir(mode=0o700, exist_ok=True)
    if not workspace.is_dir() or workspace.is_symlink():
        raise ValueError("Cursor SDK 无法使用隔离的计划目录")
    # Hooks are a distinct, file-based policy boundary in the SDK.
    if (workspace / ".cursor").exists() or (workspace / ".cursor").is_symlink():
        raise ValueError("Cursor SDK 的计划目录含有外部配置")
    return workspace


async def run(request: dict[str, Any], emit: Emit) -> dict[str, Any]:
    """Start or resume the SDK's local agent without project files, hooks or tools."""
    if request.get("permission_mode") != "plan":
        raise ValueError("Cursor SDK 当前仅支持只读计划模式")
    if request.get("channel") is not None:
        raise ValueError("Cursor SDK 仅使用 Cursor 账号的 SDK API Key")
    api_key = os.environ.get("CURSOR_API_KEY", "").strip()
    if not api_key:
        raise ValueError("未配置 Cursor SDK API Key")
    model = (request.get("model") or os.environ.get("FLUX_CURSOR_SDK_MODEL", "")).strip()
    if not model:
        raise ValueError("请选择 Cursor SDK 支持的模型")
    previous = request.get("session_id") or ""
    if previous and not _LOCAL_AGENT.fullmatch(previous):
        raise ValueError("Cursor SDK 无法续接此会话")
    workspace = _workspace(request.get("state_dir") or "")
    try:
        from cursor_sdk import AsyncClient, LocalAgentOptions
    except ImportError:
        raise RuntimeError("当前节点未安装 Cursor 官方 SDK") from None

    options = {
        "api_key": api_key,
        "model": model,
        "local": LocalAgentOptions(cwd=workspace, setting_sources=[], custom_tools={}),
        "mode": "plan",
        "tools": [],
        "disallowed_tools": ["mcp", "task"],
        "mcp_servers": {},
        "agents": {},
    }
    try:
        async with await AsyncClient.launch_bridge(workspace=workspace) as client:
            agent = (
                await client.agents.resume(previous, options)
                if previous
                else await client.agents.create(**options)
            )
            async with agent:
                if not _LOCAL_AGENT.fullmatch(agent.agent_id):
                    raise RuntimeError("Cursor SDK returned an unexpected agent ID")
                sdk_run = await agent.send(request["instruction"])
                chunks = []
                try:
                    async for delta in sdk_run.iter_text():
                        chunks.append(delta)
                        await emit("message", {"delta": delta})
                    result = await sdk_run.wait()
                except asyncio.CancelledError:
                    with suppress(Exception):
                        await asyncio.wait_for(sdk_run.cancel(), timeout=3)
                    raise
                if result.status != "finished":
                    raise RuntimeError("Cursor SDK run did not finish")
                return {"session_id": agent.agent_id, "text": result.result or "".join(chunks)}
    except Exception:
        # SDK exceptions can include transport bodies with provider credentials.
        raise RuntimeError("Cursor SDK 执行失败，请检查账号、模型与工作节点连接") from None
