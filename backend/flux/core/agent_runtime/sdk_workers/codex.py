"""Official Codex Python SDK worker for explicitly selected Responses routes."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from flux.core.agent_runtime.platforms import secure_file

_THREAD_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.IGNORECASE)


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


def _child_env(request: dict[str, Any]) -> tuple[Path, dict[str, str], str]:
    channel = request.get("channel") or {}
    if channel.get("provider") not in {"openai", "openai_compatible", "deepseek"}:
        raise ValueError("请选择兼容 Responses API 的密钥库模型")
    if channel.get("wire_api") not in {"", "responses"}:
        raise ValueError("Codex SDK 只支持 Responses API 通道")
    if not channel.get("api_key") or not channel.get("base_url") or not request.get("model"):
        raise ValueError("Codex SDK 需要指定模型、API Key 和 Base URL")
    state = Path(request.get("state_dir") or "")
    if not state.is_absolute() or not state.is_dir() or state.is_symlink():
        raise ValueError("Codex SDK 缺少隔离的会话目录")
    profile = state / "codex-home"
    workspace = state / "codex-plan"
    profile.mkdir(mode=0o700, exist_ok=True)
    workspace.mkdir(mode=0o700, exist_ok=True)
    provider = "flux_sdk_responses"
    config = profile / "config.toml"
    config.write_text(
        "\n".join(
            [
                f"model = {json.dumps(request['model'], ensure_ascii=False)}",
                f'model_provider = "{provider}"',
                'web_search = "disabled"',
                'cli_auth_credentials_store = "file"',
                "[features]",
                "shell_tool = false",
                "shell_snapshot = false",
                f"[model_providers.{provider}]",
                'name = "Flux selected API"',
                f"base_url = {json.dumps(channel['base_url'], ensure_ascii=False)}",
                'wire_api = "responses"',
                'env_key = "FLUX_CODEX_SDK_API_KEY"',
                "request_max_retries = 0",
                "stream_max_retries = 0",
                "",
            ]
        ),
        encoding="utf-8",
    )
    if not secure_file(config):
        raise ValueError("Codex SDK 配置目录的权限不符合要求")
    return (
        workspace,
        {
            "CODEX_HOME": str(profile),
            "CODEX_APP_SERVER_DISABLE_MANAGED_CONFIG": "1",
            "FLUX_CODEX_SDK_API_KEY": channel["api_key"],
        },
        provider,
    )


async def run(request, emit):
    if request.get("permission_mode") != "plan":
        raise ValueError("Codex SDK 当前只支持只读计划模式")
    workspace, env, provider = _child_env(request)
    previous = request.get("session_id") or ""
    if previous and not _THREAD_ID.fullmatch(previous):
        raise ValueError("Codex SDK 无法续接此会话")
    from openai_codex import CodexConfig
    from openai_codex.client import CodexClient

    loop = asyncio.get_running_loop()

    def execute():
        config = CodexConfig(cwd=str(workspace), env=env)
        opts = {
            "cwd": str(workspace),
            "sandbox": "read-only",
            "approvalPolicy": "never",
            "model": request["model"],
            "modelProvider": provider,
        }
        with CodexClient(config=config, approval_handler=_deny) as client:
            client.initialize()
            thread = (
                client.thread_resume(previous, opts) if previous else client.thread_start(opts)
            ).thread
            turn = client.turn_start(thread.id, request["instruction"]).turn
            text = []
            try:
                while True:
                    event = client.next_turn_notification(turn.id)
                    if event.method == "turn/completed":
                        if event.payload.turn.status.value != "completed":
                            raise RuntimeError("Codex SDK 未完成本轮")
                        return {"session_id": thread.id, "text": "".join(text)}
                    if event.method == "item/agentMessage/delta":
                        delta = event.payload.delta
                        text.append(delta)
                        asyncio.run_coroutine_threadsafe(
                            emit("message", {"delta": delta}), loop
                        ).result()
            finally:
                client.unregister_turn_notifications(turn.id)

    try:
        return await asyncio.to_thread(execute)
    except Exception:
        raise RuntimeError("Codex SDK 执行失败，请检查密钥、模型和 Responses API 地址") from None
