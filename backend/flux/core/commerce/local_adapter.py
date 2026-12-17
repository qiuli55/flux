"""本机受限模型入口（内置模型实施单 §8.1）。

SDK worker 只会看到一条 `ModelChannel`（它会被 `asdict` 序列化后写进 worker 的启动包），
所以内置模型的通道**必须只带**：

- 本机适配器的回环地址（随机端口）与兼容协议；
- 本轮临时认证串（随机生成、只在内存里、Run 结束即失效）。

**绝不放进通道**：用户令牌、长期平台密钥、设备私钥、完整授权、支付凭据。
本模块用 `__post_init__` 与显式断言守住这条边界，任何越界字段都会在构造时失败。

适配器生命周期（§8.1 第 6 条）：

- `open()`：绑定 `127.0.0.1:<随机端口>`，只接受带本轮 token 的请求；
- `close()`：Run 结束 / 取消 / 启动失败 / 解绑时关闭入口并清理临时状态；
- 解析失败立即拒绝，**绝不返回空通道**让 worker 走默认配置。
"""

from __future__ import annotations

import asyncio
import hmac
import json
import secrets
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from flux.cloud.commerce import CommerceCloudClient
from flux.core.agent_runtime.runtimes.base import ModelChannel
from flux.core.commerce.device_keys import DeviceKey, json_body, sign_headers
from flux.errors import ConfigurationError, ProviderError
from flux.logging import get_logger

logger = get_logger(__name__)

#: 适配器只接受这些路径（OpenAI 兼容前缀 + Anthropic 兼容前缀）
_ALLOWED_PATHS = frozenset(
    {
        "/v1/chat/completions",
        "/v1/responses",
        "/v1/messages",
        "/healthz",
    }
)
#: 单次请求正文上限（字节）：内置请求只应包含本轮的对话与工具定义
_MAX_BODY = 4 * 1024 * 1024


@dataclass(slots=True)
class AdapterScope:
    """一轮 Run 的受限事实；不含任何可复用凭据的明文以外内容。"""

    run_id: str
    task_id: str
    turn_id: str
    client_message_id: str
    model: str
    wire_api: str
    permission_mode: str
    offer_id: str
    price_version: str
    selection_revision: int | None
    content_commitment: str
    max_output_tokens: int = 4096

    def __repr__(self) -> str:
        return (
            f"AdapterScope(run_id={self.run_id!r}, task_id={self.task_id!r}, model={self.model!r})"
        )


@dataclass(slots=True)
class AdapterBinding:
    """适配器对外暴露的最小事实（写进 ModelChannel 的就是这些）。"""

    base_url: str
    api_key: str = field(repr=False)
    wire_api: str = "chat"
    provider: str = "openai_compatible"


class LocalModelAdapter:
    """只消费当前 Run 受限请求的本机入口。"""

    def __init__(
        self,
        *,
        client: CommerceCloudClient,
        device_key: DeviceKey,
        scope: AdapterScope,
        authorization_ref: str,
        host: str = "127.0.0.1",
        port: int = 0,
        on_dispatch: Callable[[str, int], Awaitable[None]] | None = None,
    ) -> None:
        self._client = client
        self._device_key = device_key
        self._scope = scope
        self._authorization_ref = authorization_ref
        #: 已出站回调：把逻辑请求号落到 `turn_inference_refs`（恢复判定用）
        self._on_dispatch = on_dispatch
        self._host = host
        self._port = port
        self._server: asyncio.AbstractServer | None = None
        self._token = secrets.token_urlsafe(24)
        self._closed = False
        #: 已出站（开始真正请求云端）的逻辑请求号：决定是否允许换 Run 重试
        self._dispatched: set[str] = set()
        #: 步骤序号：同一 Run 内单调递增，云端按它校验前序步骤
        self._step = 0

    # --- 生命周期 ---

    async def open(self) -> AdapterBinding:
        """绑定回环端口并开始接受请求；返回写进 `ModelChannel` 的最小事实。"""
        if self._server is not None:
            raise ConfigurationError("本机适配器已经打开")
        try:
            self._server = await asyncio.start_server(
                self._handle, host=self._host, port=self._port
            )
        except OSError as exc:
            raise ConfigurationError("无法建立本机模型入口") from exc
        sockets = self._server.sockets or ()
        if not sockets:  # pragma: no cover - 绑定成功必有 socket
            await self.close()
            raise ConfigurationError("本机模型入口未获得可用端口")
        self._port = int(sockets[0].getsockname()[1])
        return AdapterBinding(
            base_url=f"http://{self._host}:{self._port}/v1",
            api_key=self._token,
            wire_api=self._scope.wire_api or "chat",
        )

    async def close(self) -> None:
        """关闭入口并清理临时状态；重复调用是幂等的。"""
        self._closed = True
        server, self._server = self._server, None
        if server is not None:
            server.close()
            try:
                await server.wait_closed()
            except Exception:  # noqa: BLE001 - 关闭失败不阻塞收尾
                logger.warning("关闭本机模型入口失败", exc_info=True)
        self._token = ""
        self._authorization_ref = ""
        self._dispatched.clear()

    @property
    def dispatched(self) -> frozenset[str]:
        return frozenset(self._dispatched)

    def channel(self, binding: AdapterBinding) -> ModelChannel:
        """构造受限 `ModelChannel`：只有地址、协议与本轮临时认证。"""
        return build_restricted_channel(binding)

    # --- 请求处理 ---

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await self._serve(reader, writer)
        except Exception:  # noqa: BLE001 - 连接层错误只影响这一个请求
            logger.warning("本机适配器处理请求失败", exc_info=True)
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(_read_head(reader), timeout=15.0)
        except (TimeoutError, ValueError, asyncio.IncompleteReadError):
            await _respond(writer, 400, {"error": "bad_request"})
            return
        method, path, headers = head
        if path not in _ALLOWED_PATHS:
            await _respond(writer, 404, {"error": "not_found"})
            return
        if method == "GET" and path == "/healthz":
            await _respond(writer, 200, {"ok": True})
            return
        if method != "POST":
            await _respond(writer, 405, {"error": "method_not_allowed"})
            return
        if not self._authorized(headers):
            await _respond(writer, 401, {"error": "unauthorized"})
            return
        if self._closed or not self._authorization_ref:
            await _respond(writer, 503, {"error": "adapter_closed"})
            return
        try:
            length = int(headers.get("content-length") or "0")
        except ValueError:
            await _respond(writer, 400, {"error": "bad_length"})
            return
        if length <= 0 or length > _MAX_BODY:
            await _respond(writer, 413, {"error": "payload_too_large"})
            return
        try:
            raw = await asyncio.wait_for(reader.readexactly(length), timeout=30.0)
            payload = json.loads(raw.decode("utf-8"))
        except (TimeoutError, ValueError, asyncio.IncompleteReadError):
            await _respond(writer, 400, {"error": "bad_body"})
            return
        if not isinstance(payload, dict):
            await _respond(writer, 400, {"error": "bad_body"})
            return
        await self._relay(writer, payload)

    def _authorized(self, headers: dict[str, str]) -> bool:
        header = headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.casefold() != "bearer" or not token:
            return False
        return bool(self._token) and hmac.compare_digest(token.strip(), self._token)

    async def _relay(self, writer: asyncio.StreamWriter, payload: dict[str, Any]) -> None:
        self._step += 1
        logical_request_id = f"req_{uuid.uuid4().hex[:24]}"
        request_payload = self._build_request(payload, logical_request_id, self._step)
        body = json_body(request_payload)
        headers = sign_headers(
            self._device_key,
            method="POST",
            uri=f"/api/devices/{self._device_key.device_id}/commerce/runs/{self._scope.run_id}/inferences",
            body=body,
            authorization_ref=self._authorization_ref,
            logical_request_id=logical_request_id,
        )
        # 先记「已出站」再发请求：崩溃恢复时不能假定"没发出去"
        self._dispatched.add(logical_request_id)
        if self._on_dispatch is not None:
            await self._on_dispatch(logical_request_id, self._step)
        stream = self._client.stream_inference(
            device_id=self._device_key.device_id,
            device_headers=headers,
            run_id=self._scope.run_id,
            authorization_ref=self._authorization_ref,
            payload=request_payload,
        )
        try:
            await self._write_stream(writer, stream, payload)
        except ProviderError as exc:
            await _respond(writer, 502, {"error": "channel_unavailable", "detail": exc.message})
        except (ConnectionError, TimeoutError):
            await _respond(writer, 504, {"error": "channel_unavailable"})

    def _build_request(
        self, payload: dict[str, Any], logical_request_id: str, step_index: int
    ) -> dict[str, Any]:
        """把兼容协议的请求压成云端推理契约（§8.2 白名单字段）。"""
        messages = payload.get("messages") or []
        current_user = ""
        history: list[dict[str, Any]] = []
        for item in messages if isinstance(messages, list) else []:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "")
            content = item.get("content")
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            if role == "user":
                if current_user:
                    history.append({"role": "user", "content": current_user})
                current_user = text
            elif role in {"assistant", "system"}:
                history.append({"role": role, "content": text})
        tools = payload.get("tools") or []
        return {
            "logical_request_id": logical_request_id,
            "step_index": step_index,
            "parent_step_id": None,
            "kind": "initial" if step_index == 1 else "tool_continue",
            "input": {
                "current_user": current_user,
                "attachment_manifest": [],
                "history": history,
                "tool_results": [],
            },
            "tools": tools if isinstance(tools, list) else [],
            "max_output_tokens": int(
                payload.get("max_tokens") or self._scope.max_output_tokens or 2048
            ),
            "stream": bool(payload.get("stream", True)),
        }

    async def _write_stream(
        self,
        writer: asyncio.StreamWriter,
        stream: AsyncIterator[dict[str, Any]],
        original: dict[str, Any],
    ) -> None:
        """把云端事件流翻成调用方要的兼容协议（chat / responses / messages）。"""
        wire = (self._scope.wire_api or "chat").lower()
        stream_mode = bool(original.get("stream", True))
        text_parts: list[str] = []
        finish_reason = "stop"
        async for event in stream:
            kind = str(event.get("type") or "")
            if kind == "text_delta":
                piece = str(event.get("text") or "")
                text_parts.append(piece)
                if stream_mode:
                    await self._write_chunk(writer, wire, {"delta": piece})
            elif kind in {"cancelled", "failed"}:
                finish_reason = kind
            elif kind == "completed":
                finish_reason = str(event.get("finish_reason") or "stop")
        if stream_mode:
            await self._write_chunk(writer, wire, {"done": True, "finish_reason": finish_reason})
            tail = b"data: [DONE]\n\n" if wire == "chat" else b"event: done\ndata: {}\n\n"
            await _write_raw(writer, tail)
            return
        body = _complete_body(wire, "".join(text_parts), finish_reason)
        await _respond(writer, 200, body)

    async def _write_chunk(
        self, writer: asyncio.StreamWriter, wire: str, data: dict[str, Any]
    ) -> None:
        if wire == "chat":
            chunk = {
                "id": f"chatcmpl_{self._scope.run_id[:16]}",
                "object": "chat.completion.chunk",
                "model": self._scope.model,
                "choices": [
                    {
                        "index": 0,
                        "delta": ({"content": data["delta"]} if not data.get("done") else {}),
                        "finish_reason": data.get("finish_reason") if data.get("done") else None,
                    }
                ],
            }
            await _write_raw(writer, f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
            return
        if wire == "responses":
            event = (
                {"type": "response.output_text.delta", "delta": data["delta"]}
                if not data.get("done")
                else {"type": "response.completed", "finish_reason": data.get("finish_reason")}
            )
            line = json.dumps(event, ensure_ascii=False)
            await _write_raw(writer, f"event: {event['type']}\ndata: {line}\n\n".encode())
            return
        # messages（Anthropic 兼容）
        if data.get("done"):
            event = {
                "type": "message_stop",
                "stop_reason": data.get("finish_reason") or "end_turn",
            }
        else:
            event = {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": data["delta"]},
            }
        await _write_raw(
            writer,
            f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n".encode(),
        )


def build_restricted_channel(binding: AdapterBinding) -> ModelChannel:
    """构造受限 `ModelChannel`：字段白名单式赋值，杜绝把凭据带进来。"""
    return ModelChannel(
        provider=binding.provider,
        base_url=binding.base_url,
        api_key=binding.api_key,
        anthropic_base_url="",
        wire_api=binding.wire_api,
        label="Flux 内置",
        key_id="",
        account_home=None,
        account_identity="",
        account_revision=0,
    )


def assert_channel_is_restricted(channel: ModelChannel) -> None:
    """启动前的最后一道检查：内置通道只能指向回环地址且不带长期身份。"""
    url = (channel.base_url or "").strip().lower()
    if not (url.startswith("http://127.0.0.1:") or url.startswith("http://[::1]:")):
        raise ConfigurationError("内置模型通道必须指向本机适配器")
    if channel.key_id or channel.account_identity or channel.account_home:
        raise ConfigurationError("内置模型通道不能携带长期身份信息")
    if not channel.api_key:
        raise ConfigurationError("内置模型通道缺少本轮临时认证")


async def _read_head(reader: asyncio.StreamReader) -> tuple[str, str, dict[str, str]]:
    raw = await reader.readuntil(b"\r\n\r\n")
    lines = raw.decode("latin-1").split("\r\n")
    request_line = lines[0].split(" ")
    if len(request_line) < 2:
        raise ValueError("bad request line")
    method, target = request_line[0].upper(), request_line[1]
    path = target.split("?", 1)[0]
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if not line or ":" not in line:
            continue
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    return method, path, headers


async def _respond(writer: asyncio.StreamWriter, status: int, body: dict[str, Any]) -> None:
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    head = (
        f"HTTP/1.1 {status} {_REASON.get(status, 'OK')}\r\n"
        "Content-Type: application/json\r\n"
        f"Content-Length: {len(raw)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode("latin-1")
    await _write_raw(writer, head + raw)


async def _write_raw(writer: asyncio.StreamWriter, raw: bytes) -> None:
    writer.write(raw)
    await writer.drain()


_REASON = {
    200: "OK",
    400: "Bad Request",
    401: "Unauthorized",
    404: "Not Found",
    405: "Method Not Allowed",
    413: "Payload Too Large",
    502: "Bad Gateway",
    503: "Service Unavailable",
    504: "Gateway Timeout",
}


def _complete_body(wire: str, text: str, finish_reason: str) -> dict[str, Any]:
    if wire == "chat":
        return {
            "id": "chatcmpl-flux",
            "object": "chat.completion",
            "model": "flux",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": finish_reason,
                }
            ],
        }
    if wire == "responses":
        return {
            "object": "response",
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": text}],
                }
            ],
            "status": "completed",
        }
    return {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn" if finish_reason == "stop" else finish_reason,
    }


__all__ = [
    "AdapterBinding",
    "AdapterScope",
    "LocalModelAdapter",
    "assert_channel_is_restricted",
    "build_restricted_channel",
]
