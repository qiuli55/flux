"""Official Codex Python SDK worker supporting full modes, MCP, approvals, and subscriptions."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from flux.core.agent_runtime.platforms import secure_file

_THREAD_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.IGNORECASE)
_SUPPORTED_MODES = frozenset({"plan", "normal", "full", "unattended"})
_BARE_TOML_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
ApprovalRequester = Callable[[dict[str, Any]], Awaitable[tuple[bool, str]]]


def _deny(method: str, _data: dict[str, Any] | None) -> dict[str, Any]:
    if method == "item/tool/call":
        return {"success": False, "contentItems": []}
    if method == "item/permissions/requestApproval":
        return {"permissions": {}, "scope": "turn"}
    if method == "item/tool/requestUserInput":
        return {"answers": {}}
    if method in {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}:
        return {"decision": "decline"}
    raise RuntimeError("Codex SDK 请求了未接入的操作")


def _toml_key(name: str) -> str:
    return name if _BARE_TOML_KEY.fullmatch(name) else json.dumps(name, ensure_ascii=False)


def _mcp_toml_lines(mcp: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    flux_mcp = mcp.get("flux") if isinstance(mcp, dict) else None
    if isinstance(flux_mcp, dict) and flux_mcp.get("url"):
        headers = flux_mcp.get("headers") if isinstance(flux_mcp.get("headers"), dict) else {}
        hdr_pairs = [
            f"{_toml_key(str(k))} = {json.dumps(str(v), ensure_ascii=False)}"
            for k, v in headers.items()
        ]
        lines += [
            "[mcp_servers.flux]",
            f"url = {json.dumps(str(flux_mcp['url']), ensure_ascii=False)}",
            "http_headers = { " + ", ".join(hdr_pairs) + " }",
            'default_tools_approval_mode = "approve"',
            "",
        ]
    custom = mcp.get("custom") if isinstance(mcp, dict) else None
    if isinstance(custom, dict):
        for name, spec in custom.items():
            if not isinstance(spec, dict) or not spec.get("url"):
                continue
            lines += [
                f"[mcp_servers.{_toml_key(str(name))}]",
                f"url = {json.dumps(str(spec['url']), ensure_ascii=False)}",
            ]
            headers = spec.get("headers") if isinstance(spec.get("headers"), dict) else {}
            if headers:
                hdr_pairs = [
                    f"{_toml_key(str(k))} = {json.dumps(str(v), ensure_ascii=False)}"
                    for k, v in headers.items()
                ]
                lines.append("http_headers = { " + ", ".join(hdr_pairs) + " }")
            lines.append("")
    return lines


def _child_env(request: dict[str, Any], *, mode: str) -> tuple[Path, dict[str, str], str | None]:
    channel = request.get("channel") or {}
    provider_kind = str(channel.get("provider") or "").strip().lower()
    is_subscription = provider_kind == "codex_subscription"
    if not is_subscription and provider_kind not in {"openai", "openai_compatible", "deepseek"}:
        raise ValueError("Codex SDK 需要 OpenAI 兼容密钥库模型或 Codex 订阅账号")

    wire_api = str(channel.get("wire_api") or "").strip().lower()
    if not is_subscription:
        if wire_api not in {"", "chat", "responses"}:
            raise ValueError("Codex SDK 仅支持 responses 或 chat 接口协议")
        if not channel.get("api_key") or not channel.get("base_url") or not request.get("model"):
            raise ValueError("Codex SDK 需要指定模型、API Key 和 OpenAI 格式端点地址")

    state = Path(request.get("state_dir") or "")
    if not state.is_absolute() or not state.is_dir() or state.is_symlink():
        raise ValueError("Codex SDK 缺少隔离的会话目录")
    profile = state / "codex-home"
    profile.mkdir(mode=0o700, exist_ok=True)

    if mode == "plan":
        workspace = state / "codex-plan"
        workspace.mkdir(mode=0o700, exist_ok=True)
    else:
        raw_cwd = str(request.get("cwd") or "").strip()
        workspace = Path(raw_cwd) if raw_cwd else (state / "codex-plan")
        if not workspace.is_dir():
            raise ValueError("Codex SDK 缺少有效的工作区目录")

    lines: list[str] = []
    thinking = str(request.get("thinking_level") or "").strip().lower()
    if thinking in {"none", "low", "medium", "high"}:
        lines.append(f'model_reasoning_effort = "{thinking}"')
    if request.get("model"):
        lines.append(f"model = {json.dumps(request['model'], ensure_ascii=False)}")

    provider_name: str | None = None
    env: dict[str, str] = {
        "CODEX_HOME": str(profile),
        "CODEX_APP_SERVER_DISABLE_MANAGED_CONFIG": "1",
    }

    if is_subscription:
        account_home = Path(str(channel.get("account_home") or ""))
        auth_src = account_home / "auth.json"
        if not auth_src.is_file():
            raise ValueError("所选 Codex 订阅账号缺少登录态，请先完成授权")
        auth_dst = profile / "auth.json"
        shutil.copy2(auth_src, auth_dst)
        secure_file(auth_dst)
    else:
        provider_name = "flux_sdk_provider"
        resolved_wire = wire_api or ("responses" if provider_kind == "openai" else "chat")
        lines.append(f'model_provider = "{provider_name}"')
        env["FLUX_CODEX_SDK_API_KEY"] = str(channel["api_key"])

    lines += [
        'web_search = "disabled"',
        'cli_auth_credentials_store = "file"',
        "[features]",
        f"shell_tool = {'false' if mode == 'plan' else 'true'}",
        "shell_snapshot = false",
        "",
    ]
    if provider_name is not None:
        resolved_wire = wire_api or ("responses" if provider_kind == "openai" else "chat")
        lines += [
            f"[model_providers.{provider_name}]",
            'name = "Flux selected API"',
            f"base_url = {json.dumps(str(channel['base_url']), ensure_ascii=False)}",
            f'wire_api = "{resolved_wire}"',
            'env_key = "FLUX_CODEX_SDK_API_KEY"',
            "request_max_retries = 0",
            "stream_max_retries = 0",
            "",
        ]

    lines += _mcp_toml_lines(request.get("mcp") or {})
    config = profile / "config.toml"
    config.write_text("\n".join(lines), encoding="utf-8")
    if not secure_file(config):
        raise ValueError("Codex SDK 配置目录的权限不符合要求")
    return workspace, env, provider_name


async def run(
    request: dict[str, Any],
    emit: Callable[[str, dict[str, Any]], Awaitable[None]],
    *,
    request_approval: ApprovalRequester | None = None,
) -> dict[str, Any]:
    mode = str(request.get("permission_mode") or "normal").strip().lower()
    if mode not in _SUPPORTED_MODES:
        raise ValueError(f"Codex SDK 不支持的权限模式：{mode}")
    workspace, env, provider = _child_env(request, mode=mode)
    previous = request.get("session_id") or ""
    if previous and not _THREAD_ID.fullmatch(previous):
        raise ValueError("Codex SDK 无法续接此会话")

    from openai_codex import CodexConfig
    from openai_codex.client import CodexClient

    loop = asyncio.get_running_loop()

    def approval_handler(method: str, data: dict[str, Any] | None) -> dict[str, Any]:
        if mode == "plan" or request_approval is None:
            return _deny(method, data)
        body = data if isinstance(data, dict) else {}
        if method == "item/commandExecution/requestApproval":
            cmd = str(body.get("command") or body.get("parsedCmd") or "")
            allow, _ = asyncio.run_coroutine_threadsafe(
                request_approval({"kind": "command", "tool": "shell", "command": cmd}), loop
            ).result()
            return {"decision": "accept" if allow else "decline"}
        if method == "item/fileChange/requestApproval":
            path = str(body.get("path") or body.get("filePath") or "")
            allow, _ = asyncio.run_coroutine_threadsafe(
                request_approval({"kind": "edit", "tool": "file_change", "path": path}), loop
            ).result()
            return {"decision": "accept" if allow else "decline"}
        return _deny(method, data)

    def execute() -> dict[str, Any]:
        config = CodexConfig(cwd=str(workspace), env=env)
        opts: dict[str, Any] = {
            "cwd": str(workspace),
            "sandbox": "read-only" if mode == "plan" else "workspace-write",
            "approvalPolicy": "never" if mode == "plan" else "on-request",
        }
        if request.get("model"):
            opts["model"] = request["model"]
        if provider is not None:
            opts["modelProvider"] = provider

        with CodexClient(config=config, approval_handler=approval_handler) as client:
            client.initialize()
            thread = (
                client.thread_resume(previous, opts) if previous else client.thread_start(opts)
            ).thread
            turn = client.turn_start(thread.id, request["instruction"]).turn
            text: list[str] = []
            try:
                while True:
                    event = client.next_turn_notification(turn.id)
                    if event.method == "turn/completed":
                        if event.payload.turn.status.value != "completed":
                            raise RuntimeError("Codex SDK 未完成本轮")
                        usage = getattr(event.payload.turn, "usage", None)
                        if usage is not None:
                            asyncio.run_coroutine_threadsafe(
                                emit(
                                    "usage",
                                    {
                                        "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
                                        "output_tokens": int(
                                            getattr(usage, "output_tokens", 0) or 0
                                        ),
                                        "cache_read_tokens": int(
                                            getattr(usage, "cached_input_tokens", 0) or 0
                                        ),
                                    },
                                ),
                                loop,
                            ).result()
                        return {"session_id": thread.id, "text": "".join(text)}
                    if event.method == "item/agentMessage/delta":
                        delta = event.payload.delta
                        text.append(delta)
                        asyncio.run_coroutine_threadsafe(
                            emit("message", {"delta": delta}), loop
                        ).result()
                    elif event.method == "item/reasoning/summaryTextDelta":
                        delta = getattr(event.payload, "delta", "")
                        if delta:
                            asyncio.run_coroutine_threadsafe(
                                emit("thinking", {"delta": delta}), loop
                            ).result()
                    elif event.method == "item/started":
                        item = getattr(event.payload, "item", None)
                        item_type = str(getattr(item, "type", "") or "")
                        if item_type in {"commandExecution", "mcpToolCall", "fileChange"}:
                            asyncio.run_coroutine_threadsafe(
                                emit(
                                    "tool_call",
                                    {
                                        "call_id": str(getattr(item, "id", "") or ""),
                                        "name": str(getattr(item, "tool", "") or item_type),
                                        "input": str(
                                            getattr(item, "command", "")
                                            or getattr(item, "arguments", "")
                                            or ""
                                        )[:600],
                                    },
                                ),
                                loop,
                            ).result()
                    elif event.method == "item/completed":
                        item = getattr(event.payload, "item", None)
                        item_type = str(getattr(item, "type", "") or "")
                        if item_type in {"commandExecution", "mcpToolCall", "fileChange"}:
                            asyncio.run_coroutine_threadsafe(
                                emit(
                                    "tool_result",
                                    {
                                        "call_id": str(getattr(item, "id", "") or ""),
                                        "name": str(getattr(item, "tool", "") or item_type),
                                        "output": str(
                                            getattr(item, "aggregatedOutput", "")
                                            or getattr(item, "result", "")
                                            or ""
                                        )[:2000],
                                        "is_error": str(getattr(item, "status", "") or "")
                                        == "failed",
                                    },
                                ),
                                loop,
                            ).result()
            finally:
                client.unregister_turn_notifications(turn.id)

    try:
        return await asyncio.to_thread(execute)
    except ValueError:
        raise
    except Exception:
        raise RuntimeError("Codex SDK 执行失败，请检查密钥、模型和端点地址") from None
