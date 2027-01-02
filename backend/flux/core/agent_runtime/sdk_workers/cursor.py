"""Cursor's official Python SDK adapter (full permission modes + MCP)."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

from flux.core.agent_runtime.sdk_workers.tool_events import activity

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]
_LOCAL_AGENT = re.compile(
    r"agent-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",
    re.IGNORECASE,
)


def _plan_workspace(state_dir: str) -> Path:
    state = Path(state_dir)
    if not state.is_absolute() or not state.is_dir() or state.is_symlink():
        raise ValueError("Cursor SDK 缺少隔离的会话目录")
    workspace = state / "cursor-plan"
    workspace.mkdir(mode=0o700, exist_ok=True)
    if not workspace.is_dir() or workspace.is_symlink():
        raise ValueError("Cursor SDK 无法使用隔离的计划目录")
    if (workspace / ".cursor").exists() or (workspace / ".cursor").is_symlink():
        raise ValueError("Cursor SDK 的计划目录含有外部配置")
    return workspace


async def _stream(sdk_run: Any, emit: Emit):
    if not callable(getattr(sdk_run, "stream", None)):
        async for delta in sdk_run.iter_text():
            yield delta
        return
    # Cursor iter_text() consumes this same iterator and discards non-text packets.
    async for item in sdk_run.stream():
        if item.type == "assistant":
            for block in item.message.content:
                if text := getattr(block, "text", ""):
                    yield text
        elif item.type == "tool_call" and item.call_id:
            terminal = item.status in ("completed", "error", "failed")
            await emit(
                *activity(
                    item.call_id,
                    item.name,
                    item.args,
                    failed=item.status != "completed" if terminal else None,
                )
            )


async def run(request: dict[str, Any], emit: Emit) -> dict[str, Any]:
    """Start or resume Cursor's official SDK local agent."""
    mode = str(request.get("permission_mode") or "normal").strip().lower()
    is_plan = mode == "plan"

    channel = request.get("channel")
    api_key = ""
    if channel is not None:
        api_key = str(channel.get("api_key") or "").strip()
    if not api_key:
        api_key = os.environ.get("CURSOR_API_KEY", "").strip()
    if not api_key:
        raise ValueError("未配置 Cursor SDK API Key（CURSOR_API_KEY）")

    model = (request.get("model") or os.environ.get("FLUX_CURSOR_SDK_MODEL", "")).strip()
    if not model:
        raise ValueError("请选择 Cursor SDK 支持的模型")

    previous = request.get("session_id") or ""
    if previous and not _LOCAL_AGENT.fullmatch(previous):
        raise ValueError("Cursor SDK 无法续接此会话")

    if is_plan:
        workspace = _plan_workspace(request.get("state_dir") or "")
    else:
        cwd = str(request.get("cwd") or "").strip()
        workspace = Path(cwd) if cwd else _plan_workspace(request.get("state_dir") or "")

    try:
        from cursor_sdk import AsyncClient, LocalAgentOptions
    except ImportError:
        raise RuntimeError("当前节点未安装 Cursor 官方 SDK（cursor-sdk==1.5.5）") from None

    mcp_servers: dict[str, Any] = {}
    mcp_url = str(request.get("mcp_url") or "").strip()
    mcp_token = str(request.get("mcp_token") or "").strip()
    if not is_plan and mcp_url:
        headers = {"Authorization": f"Bearer {mcp_token}"} if mcp_token else {}
        mcp_servers["flux"] = {"url": mcp_url, "headers": headers}

    options: dict[str, Any] = {
        "api_key": api_key,
        "model": model,
        "local": LocalAgentOptions(cwd=workspace, setting_sources=[], custom_tools={}),
        "mode": "plan" if is_plan else "agent",
        "mcp_servers": mcp_servers,
        "agents": {},
    }
    if is_plan:
        options["tools"] = []
        options["disallowed_tools"] = ["mcp", "task"]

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
                    async for delta in _stream(sdk_run, emit):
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
        raise RuntimeError("Cursor SDK 执行失败，请检查账号、模型与工作节点连接") from None
