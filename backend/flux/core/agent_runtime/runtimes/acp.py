# DEPRECATED: legacy direct vendor CLI protocol. See docs/AGENT_SDK.md.
"""Flux client for native ACP stdio agents."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

from flux.errors import ConfigurationError

# These are native modes advertised by each vendor. A missing mode fails before prompting.
ACP_PLAN_MODES = {
    "cursor": ("ask", "plan"),
    "antigravity": ("plan",),
    "kiro": ("plan", "planner"),
    "copilot": ("plan",),
    "gemini": ("plan",),
}

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]


class AcpSession:
    def __init__(self, process: Any, runtime: str, emit: Emit, *, vault: bool = False) -> None:
        self._stdin = process.popen.stdin
        self._stdout = process.popen.stdout
        self._runtime = runtime
        self._vault = vault
        self._emit = emit
        self._next_id = 0
        self._session_id = ""
        self._prompting = False

    def _send(self, message: dict[str, Any]) -> None:
        if self._stdin is None:
            raise ConfigurationError("ACP 输入管道已关闭")
        self._stdin.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n")
        self._stdin.flush()

    async def _request(
        self, method: str, params: dict[str, Any], *, timeout: float = 30
    ) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        await asyncio.to_thread(self._send, {"id": request_id, "method": method, "params": params})
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise ConfigurationError(f"ACP 请求超时：{method}")
            line = await asyncio.wait_for(asyncio.to_thread(self._stdout.readline), remaining)
            if not line:
                raise ConfigurationError("Agent 退出，ACP 会话提前断开")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                continue
            if "method" in message:
                await self._server_message(message)
            elif message.get("id") == request_id:
                if message.get("error"):
                    detail = message["error"]
                    if isinstance(detail, dict) and detail.get("code") == -32000:
                        if self._vault:
                            raise ConfigurationError(
                                "Agent 拒绝密钥通道，请检查 API Key 和 CLI 版本"
                            )
                        raise ConfigurationError("Agent 需要登录，请在工作节点用官方 CLI 完成授权")
                    raise ConfigurationError(f"Agent 拒绝 ACP 请求：{method}")
                result = message.get("result")
                return result if isinstance(result, dict) else {}

    async def _server_message(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        if "id" in message:
            response: dict[str, Any] = {"id": message["id"]}
            if method == "session/request_permission":
                response["result"] = {"outcome": {"outcome": "cancelled"}}
            else:
                response["error"] = {"code": -32601, "message": "Client capability unavailable"}
            await asyncio.to_thread(self._send, response)
            return
        if not self._prompting or method != "session/update":
            return
        if params.get("sessionId") != self._session_id:
            return
        update = params.get("update")
        if not isinstance(update, dict):
            return
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content")
            if isinstance(content, dict) and content.get("type") == "text":
                text = content.get("text")
                if isinstance(text, str) and text:
                    await self._emit("message", {"text": text, "phase": "answer"})
        elif kind in ("tool_call", "tool_call_update"):
            title = update.get("title")
            call_id = update.get("toolCallId")
            if isinstance(call_id, str) and call_id:
                status = str(update.get("status") or "running")
                event = "tool_result" if status in ("completed", "failed") else "tool_call"
                await self._emit(
                    event,
                    {
                        "name": title
                        if isinstance(title, str)
                        else str(update.get("kind") or "工具"),
                        "call_id": call_id,
                        "status": status,
                    },
                )

    async def run(
        self, *, cwd: str, prompt: str, previous: str, model_ids: tuple[str, ...], timeout: float
    ) -> tuple[str, str]:
        server = await self._request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "flux", "title": "Flux", "version": "0.1.0"},
            },
        )
        if server.get("protocolVersion") != 1:
            raise ConfigurationError("Agent 不支持 Flux 的 ACP v1 协议")
        params = {"cwd": cwd, "mcpServers": []}
        capabilities = server.get("agentCapabilities") or {}
        if previous and capabilities.get("loadSession") is True:
            session = await self._request("session/load", {**params, "sessionId": previous})
            self._session_id = previous
        else:
            session = await self._request("session/new", params)
            self._session_id = session.get("sessionId") or ""
        if not self._session_id:
            raise ConfigurationError("Agent 未返回 ACP 会话 ID")
        await self._set_plan_mode(session)
        if model_ids:
            await self._set_model(session, model_ids)
        self._prompting = True
        result = await self._request(
            "session/prompt",
            {
                "sessionId": self._session_id,
                "prompt": [{"type": "text", "text": prompt}],
            },
            timeout=timeout,
        )
        resumable = self._session_id if capabilities.get("loadSession") is True else ""
        return resumable, str(result.get("stopReason") or "")

    async def _set_plan_mode(self, session: dict[str, Any]) -> None:
        preferred = ACP_PLAN_MODES[self._runtime]
        for option in session.get("configOptions") or []:
            if not isinstance(option, dict) or option.get("category") != "mode":
                continue
            values = {
                item.get("value") for item in option.get("options", []) if isinstance(item, dict)
            }
            mode = next((item for item in preferred if item in values), None)
            if mode and option.get("id"):
                await self._request(
                    "session/set_config_option",
                    {
                        "sessionId": self._session_id,
                        "configId": option["id"],
                        "value": mode,
                    },
                )
                return
        legacy = session.get("modes") or {}
        values = {
            item.get("id") for item in legacy.get("availableModes", []) if isinstance(item, dict)
        }
        mode = next((item for item in preferred if item in values), None)
        if not mode:
            raise ConfigurationError("Agent 未声明可用的原生只读模式，本轮未发送")
        await self._request("session/set_mode", {"sessionId": self._session_id, "modeId": mode})

    async def _set_model(self, session: dict[str, Any], model_ids: tuple[str, ...]) -> None:
        for option in session.get("configOptions") or []:
            if not isinstance(option, dict) or option.get("category") != "model":
                continue
            if option.get("currentValue") in model_ids:
                return
            values = set()
            for item in option.get("options") or []:
                if not isinstance(item, dict):
                    continue
                if isinstance(item.get("value"), str):
                    values.add(item["value"])
                for grouped in item.get("options") or []:
                    if isinstance(grouped, dict) and isinstance(grouped.get("value"), str):
                        values.add(grouped["value"])
            selected = next((model_id for model_id in model_ids if model_id in values), None)
            if selected:
                await self._request(
                    "session/set_config_option",
                    {
                        "sessionId": self._session_id,
                        "configId": option["id"],
                        "value": selected,
                    },
                )
                return
        legacy = session.get("models") or {}
        if legacy.get("currentModelId") in model_ids:
            return
        available = {
            item["modelId"]
            for item in legacy.get("availableModels", [])
            if isinstance(item, dict) and isinstance(item.get("modelId"), str)
        }
        selected = next((model_id for model_id in model_ids if model_id in available), None)
        if selected:
            await self._request(
                "session/set_model", {"sessionId": self._session_id, "modelId": selected}
            )
            return
        raise ConfigurationError("Agent 未声明所选模型，请检查模型 ID、凭据和 CLI 版本")
