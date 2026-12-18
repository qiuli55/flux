"""本机受限模型入口（内置模型实施单 §8.1 / §8.3）。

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

工具调用（§8.3）：

- 云端事件 `tool_call_delta`（参数分片）只用于拼装，**不直接交给 SDK**；
- `tool_call_ready` 才带受信 `tool_call_id`，此时参数已完整、云端已绑定 Run 与工具名，
  适配器把整条调用一次性翻成调用方协议的增量（chat 的 `tool_calls`、responses 的
  `function_call` 事件、messages 的 `tool_use` 块）；
- 工具结果续答是**新的逻辑请求号**，但仍在同一个 Run、同一份授权上限内，不重新兑换授权；
- 同一 `tool_call_id` 只能核销一次（`ToolCallLedger.consume`），跨 Run 或工具名不符都拒绝。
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
#: 云端分配的受信工具调用号前缀（B 的 `issue_tool_call` 用 `tc_` + 24 位十六进制）。
#: 只有这种号才受本地账本约束：其它 id 来自续接会话的历史，云端从未签发过。
TRUSTED_TOOL_ID_PREFIX = "tc_"


class ToolCallError(Exception):
    """工具调用不合法：未知 ID、跨 Run、工具名不符、重复生效。"""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass(slots=True)
class IssuedToolCall:
    """一条已由云端绑定、可以交给 SDK 的工具调用。"""

    tool_call_id: str
    tool_name: str
    arguments: str
    run_id: str
    step_index: int = 0


def _tool_keys(event: dict[str, Any]) -> list[str]:
    """事件里所有可用来归属同一次工具调用的键（分片与 ready 可能各带一部分）。"""
    keys: list[str] = []
    for name in ("index", "tool_index", "tool_call_id", "tool_name", "name"):
        value = event.get(name)
        if value is not None and str(value) != "":
            keys.append(f"{name}:{value}")
    return keys


def _fragment_of(event: dict[str, Any]) -> str:
    for name in ("arguments_delta", "delta", "arguments", "text"):
        value = event.get(name)
        if value is not None:
            return str(value)
    return ""


def _valid_arguments(arguments: str) -> bool:
    """工具参数必须是 JSON 对象（空参数视为 `{}`）。"""
    if not arguments.strip():
        return True
    try:
        parsed = json.loads(arguments)
    except ValueError:
        return False
    return isinstance(parsed, dict)


class ToolCallLedger:
    """云端受信 `tool_call_id` 的本地账本。

    - `record_delta`：按流内序号累积参数分片，只做预览，不交给 SDK；
    - `mark_ready`：分片完整且云端已绑定 ID 后才生效；同一 ID 的重复 ready 返回 None
      （流重放不会让节点重复写文件）；
    - `consume`：工具结果续答时核销；同一 ID 只能核销一次，跨 Run 或工具名不符都拒绝。
    """

    def __init__(self) -> None:
        self._fragments: dict[str, list[str]] = {}
        self._names: dict[str, str] = {}
        self._issued: dict[str, IssuedToolCall] = {}
        self._consumed: set[str] = set()

    @property
    def issued(self) -> dict[str, IssuedToolCall]:
        return dict(self._issued)

    @property
    def consumed(self) -> frozenset[str]:
        return frozenset(self._consumed)

    def record_delta(self, event: dict[str, Any]) -> None:
        """累积一段参数分片；没有任何可用归属键时丢弃。"""
        keys = _tool_keys(event)
        if not keys:
            return
        primary = keys[0]
        bucket = self._fragments.get(primary)
        if bucket is None:
            bucket = []
            self._fragments[primary] = bucket
        for key in keys:
            self._fragments.setdefault(key, bucket)
        bucket.append(_fragment_of(event))
        name = str(event.get("tool_name") or event.get("name") or "")
        if name:
            for key in keys:
                self._names.setdefault(key, name)

    def assembled(self, event: dict[str, Any]) -> str:
        """已累积的分片拼装结果（只读，不清空）。"""
        return "".join(self._fragments_of(_tool_keys(event)))

    def _fragments_of(self, keys: list[str]) -> list[str]:
        """按出现顺序拼出分片；同一 bucket 被多个键别名指向时只取一次。"""
        seen: set[int] = set()
        pieces: list[str] = []
        for key in keys:
            bucket = self._fragments.get(key)
            if bucket is None or id(bucket) in seen:
                continue
            seen.add(id(bucket))
            pieces.extend(bucket)
        return pieces

    def mark_ready(self, event: dict[str, Any], *, run_id: str) -> IssuedToolCall | None:
        """把 ready 事件变成一条可下发的调用；重复 ready 返回 None。"""
        tool_call_id = str(event.get("tool_call_id") or "").strip()
        if not tool_call_id:
            raise ToolCallError("tool_call_id_missing", "ready 事件缺少受信 tool_call_id")
        if tool_call_id in self._issued:
            return None
        keys = _tool_keys(event)
        name = str(event.get("tool_name") or event.get("name") or "")
        if not name:
            for key in keys:
                name = self._names.get(key, "")
                if name:
                    break
        if not name:
            raise ToolCallError("tool_name_missing", "ready 事件缺少工具名")
        arguments = event.get("arguments")
        if not isinstance(arguments, str):
            arguments = "".join(self._fragments_of(keys))
        for key in keys:
            self._fragments.pop(key, None)
        record = IssuedToolCall(
            tool_call_id=tool_call_id,
            tool_name=name,
            arguments=arguments,
            run_id=str(event.get("run_id") or run_id),
            step_index=int(event.get("step_index") or 0),
        )
        self._issued[tool_call_id] = record
        return record

    def consume(self, tool_call_id: str, *, run_id: str, tool_name: str = "") -> IssuedToolCall:
        """核销一条工具结果；同一 ID 只能生效一次。"""
        record = self._issued.get(tool_call_id)
        if record is None:
            raise ToolCallError("tool_call_unknown", f"未知的 tool_call_id {tool_call_id!r}")
        if record.run_id != run_id:
            raise ToolCallError("tool_call_foreign_run", "tool_call_id 不属于该 Run")
        if tool_name and record.tool_name != tool_name:
            raise ToolCallError("tool_call_name_mismatch", "tool_call_id 与工具名不匹配")
        if tool_call_id in self._consumed:
            raise ToolCallError("tool_call_replayed", "tool_call_id 已经生效过，不能重复执行")
        self._consumed.add(tool_call_id)
        return record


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
        grant_ref: str = "",
        host: str = "127.0.0.1",
        port: int = 0,
        on_dispatch: Callable[[str, int], Awaitable[None]] | None = None,
    ) -> None:
        self._client = client
        self._device_key = device_key
        self._scope = scope
        self._authorization_ref = authorization_ref
        #: `x-flux-grant` 的内容：用户授权引用（兑换 Run 用的那个 grant_id）
        self._grant_ref = grant_ref or authorization_ref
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
        #: 上一步的逻辑请求号：续答步骤的 `parent_step_id`
        self._last_request_id: str | None = None
        #: 本 Run 的工具调用账本：同一 `tool_call_id` 只能生效一次
        self._tool_calls = ToolCallLedger()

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
        self._grant_ref = ""
        self._dispatched.clear()

    @property
    def dispatched(self) -> frozenset[str]:
        return frozenset(self._dispatched)

    @property
    def tool_calls(self) -> ToolCallLedger:
        return self._tool_calls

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
        if not self._allowed_path(path):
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

    def _allowed_path(self, path: str) -> bool:
        return path in _ALLOWED_PATHS

    def _authorized(self, headers: dict[str, str]) -> bool:
        header = headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme.casefold() != "bearer" or not token:
            return False
        return bool(self._token) and hmac.compare_digest(token.strip(), self._token)

    async def _relay(self, writer: asyncio.StreamWriter, payload: dict[str, Any]) -> None:
        parent_step_id = self._last_request_id
        step_index = self._step + 1
        logical_request_id = f"req_{uuid.uuid4().hex[:24]}"
        try:
            request_payload = self._build_request(
                payload, logical_request_id, step_index, parent_step_id
            )
        except ToolCallError as exc:
            # 工具结果指向未知 / 跨 Run / 重复生效的 ID：不出站、不花钱
            logger.warning("内置模型工具结果被拒：%s（%s）", exc.reason, exc.code)
            await _respond(writer, 409, {"error": exc.code, "detail": exc.reason})
            return
        self._step = step_index
        self._last_request_id = logical_request_id
        body = json_body(request_payload)
        # 适配器是设备侧：它知道真实字节与真实目标，签名在这里做
        headers = sign_headers(
            self._device_key,
            method="POST",
            url=self._client.target_uri(
                f"/api/devices/{self._device_key.device_id}/commerce/runs/{self._scope.run_id}"
                "/inferences"
            ),
            body=body,
            authorization_ref=self._grant_ref,
            logical_request_id=logical_request_id,
        )
        # 先记「已出站」再发请求：崩溃恢复时不能假定"没发出去"
        self._dispatched.add(logical_request_id)
        if self._on_dispatch is not None:
            await self._on_dispatch(logical_request_id, step_index)
        stream = self._client.stream_inference(
            device_id=self._device_key.device_id,
            device_headers=headers,
            run_id=self._scope.run_id,
            authorization_ref=self._authorization_ref,
            payload=request_payload,
            body=body,
        )
        try:
            await self._write_stream(writer, stream, payload)
        except (ProviderError, ConnectionError, TimeoutError) as exc:
            if payload.get("stream", True):
                await self._stream_error(writer, self._scope.wire_api, "channel_unavailable")
            else:
                await _respond(
                    writer,
                    502 if isinstance(exc, ProviderError) else 504,
                    {"error": "channel_unavailable"},
                )

    @staticmethod
    async def _stream_error(writer: asyncio.StreamWriter, wire: str, reason: str) -> None:
        error = {"type": "error", "error": {"type": "api_error", "message": reason}}
        prefix = "" if wire == "chat" else "event: error\n"
        await _write_raw(writer, f"{prefix}data: {json.dumps(error)}\n\n".encode())

    def _build_request(
        self,
        payload: dict[str, Any],
        logical_request_id: str,
        step_index: int,
        parent_step_id: str | None,
    ) -> dict[str, Any]:
        """把兼容协议的请求压成云端推理契约（§8.2 白名单字段）。"""
        messages = payload.get("input", payload.get("messages", []))
        if isinstance(messages, str):
            messages = [{"role": "user", "content": messages}]
        normalized = []
        instructions = payload.get("instructions") or payload.get("system")
        if instructions:
            normalized.append({"role": "system", "content": instructions})
        for msg in messages if isinstance(messages, list) else []:
            if not isinstance(msg, dict):
                continue
            if msg.get("type") == "function_call_output":
                normalized.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.get("call_id"),
                        "content": msg.get("output"),
                    }
                )
                continue
            content = msg.get("content")
            if not isinstance(content, list):
                normalized.append(msg)
                continue
            parts = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    normalized.append(
                        {
                            "role": "tool",
                            "tool_call_id": block.get("tool_use_id"),
                            "content": block.get("content"),
                            "is_error": block.get("is_error"),
                        }
                    )
                elif isinstance(block, dict) and block.get("type") in {
                    "text",
                    "input_text",
                    "output_text",
                }:
                    parts.append(str(block.get("text", "")))
                else:
                    parts.append(json.dumps(block, ensure_ascii=False))
            if parts:
                normalized.append({**msg, "content": "".join(parts)})
        messages = normalized
        current_user = ""
        history: list[dict[str, Any]] = []
        tool_results: list[dict[str, Any]] = []
        for item in messages if isinstance(messages, list) else []:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "")
            content = item.get("content")
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            if role == "tool":
                result = self._tool_result(item, text)
                if result is not None:
                    tool_results.append(result)
            elif role == "user":
                if current_user:
                    history.append({"role": "user", "content": current_user})
                current_user = text
            elif role in {"assistant", "system"}:
                history.append({"role": role, "content": text})
        return {
            "logical_request_id": logical_request_id,
            "step_index": step_index,
            "parent_step_id": parent_step_id,
            "kind": "initial" if step_index == 1 else "tool_continue",
            "input": {
                "current_user": current_user,
                "attachment_manifest": [],
                "history": history,
                "tool_results": tool_results,
            },
            "tools": _normalize_tools(payload.get("tools")),
            "max_output_tokens": int(
                payload.get("max_output_tokens")
                or payload.get("max_tokens")
                or self._scope.max_output_tokens
                or 2048
            ),
            "stream": bool(payload.get("stream", True)),
        }

    def _tool_result(self, item: dict[str, Any], text: str) -> dict[str, Any] | None:
        """把调用方的工具结果翻成云端字段，并核销受信 `tool_call_id`。"""
        tool_call_id = str(item.get("tool_call_id") or item.get("id") or "").strip()
        if not tool_call_id:
            return None
        result = {
            "tool_call_id": tool_call_id,
            "output": text,
            "is_error": bool(item.get("is_error")),
        }
        if not tool_call_id.startswith(TRUSTED_TOOL_ID_PREFIX):
            # 续接会话带回来的历史结果：云端没签发过这个号，原样作为上下文
            return result
        record = self._tool_calls.consume(
            tool_call_id,
            run_id=self._scope.run_id,
            tool_name=str(item.get("name") or item.get("tool_name") or ""),
        )
        result["name"] = record.tool_name
        return result

    async def _write_stream(
        self,
        writer: asyncio.StreamWriter,
        stream: AsyncIterator[dict[str, Any]],
        original: dict[str, Any],
    ) -> None:
        """把云端事件流翻成调用方要的兼容协议（chat / responses / messages）。"""
        wire = (self._scope.wire_api or "chat").lower()
        stream_mode = bool(original.get("stream", True))
        if stream_mode:
            # 流式响应必须先写状态行与 SSE 头，否则调用方连响应都解析不了
            await _write_raw(writer, _sse_head())
        text_parts: list[str] = []
        tool_calls: list[IssuedToolCall] = []
        finish_reason = "interrupted"
        async for event in stream:
            kind = str(event.get("type") or "")
            if kind == "text_delta":
                piece = str(event.get("text") or "")
                text_parts.append(piece)
                if stream_mode:
                    await self._write_chunk(writer, wire, {"delta": piece})
            elif kind == "tool_call_delta":
                # 分片只用于拼装：参数没完整、也没有受信 ID 前绝不交给 SDK
                self._tool_calls.record_delta(event)
            elif kind == "tool_call_ready":
                record = await self._emit_tool_call(
                    writer, wire, stream_mode, event, len(tool_calls)
                )
                if record is not None:
                    tool_calls.append(record)
            elif kind in {"cancelled", "failed"}:
                finish_reason = kind
                break
            elif kind == "completed":
                finish_reason = str(event.get("finish_reason") or "stop")
        if finish_reason in {"failed", "cancelled", "interrupted"}:
            error = {"type": "error", "error": {"type": "api_error", "message": finish_reason}}
            if not stream_mode:
                await _respond(writer, 502, error)
            else:
                await self._stream_error(writer, wire, finish_reason)
            return
        if tool_calls and finish_reason == "stop":
            finish_reason = "tool_calls"
        if stream_mode:
            await self._write_chunk(writer, wire, {"done": True, "finish_reason": finish_reason})
            tail = b"data: [DONE]\n\n" if wire == "chat" else b"event: done\ndata: {}\n\n"
            await _write_raw(writer, tail)
            return
        body = _complete_body(wire, "".join(text_parts), finish_reason, tool_calls)
        await _respond(writer, 200, body)

    async def _emit_tool_call(
        self,
        writer: asyncio.StreamWriter,
        wire: str,
        stream_mode: bool,
        event: dict[str, Any],
        index: int,
    ) -> IssuedToolCall | None:
        """一条 ready 事件 → 对应协议的一次完整工具调用增量。"""
        try:
            record = self._tool_calls.mark_ready(event, run_id=self._scope.run_id)
        except ToolCallError as exc:
            logger.warning("内置模型工具调用被拒：%s（%s）", exc.reason, exc.code)
            return None
        if record is None:
            # 流重放：同一 tool_call_id 只生效一次
            logger.info("内置模型工具调用重复 ready，已忽略 %s", event.get("tool_call_id"))
            return None
        if not _valid_arguments(record.arguments):
            logger.warning("内置模型工具参数不是合法 JSON 对象，已跳过 %s", record.tool_call_id)
            return None
        if stream_mode:
            for frame in _tool_frames(
                wire,
                record,
                index,
                completion_id=f"chatcmpl_{self._scope.run_id[:16]}",
                model=self._scope.model,
            ):
                await _write_raw(writer, frame)
        return record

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
                "stop_reason": _stop_reason(data.get("finish_reason") or "stop"),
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


def _stop_reason(finish_reason: str) -> str:
    """内部 finish_reason → Anthropic `stop_reason`。"""
    if finish_reason == "tool_calls":
        return "tool_use"
    if finish_reason == "cancelled":
        return "end_turn"
    return "end_turn" if finish_reason == "stop" else finish_reason


def _normalize_tools(tools: Any) -> list[dict[str, Any]]:
    """OpenAI / Anthropic 风格的工具定义 → 云端白名单形状（`name` + `input_schema`）。

    云端 `ToolSpecIn` 禁止额外字段，原样转发 `type` / `function` 会被 422 拒掉。
    """
    if not isinstance(tools, list):
        return []
    normalized: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        function = tool.get("function") if isinstance(tool.get("function"), dict) else tool
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        schema = function.get("input_schema")
        if not isinstance(schema, dict):
            schema = function.get("parameters")
        normalized.append(
            {"name": name[:128], "input_schema": schema if isinstance(schema, dict) else {}}
        )
        if len(normalized) >= 64:
            break
    return normalized


def _tool_frames(
    wire: str, call: IssuedToolCall, index: int, *, completion_id: str, model: str
) -> list[bytes]:
    """一条工具调用在对应协议里的完整增量帧。"""
    if wire == "chat":
        chunk = {
            # 同一次补全的所有分片必须共用一个 id，客户端按它归属
            "id": completion_id,
            "object": "chat.completion.chunk",
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [
                            {
                                "index": index,
                                "id": call.tool_call_id,
                                "type": "function",
                                "function": {
                                    "name": call.tool_name,
                                    "arguments": call.arguments or "{}",
                                },
                            }
                        ]
                    },
                    "finish_reason": None,
                }
            ],
        }
        return [f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode()]
    if wire == "responses":
        item = _function_item(call, index)
        events = [
            {
                "type": "response.output_item.added",
                "output_index": 1 + index,
                "item": {**item, "arguments": "", "status": "in_progress"},
            },
            {
                "type": "response.function_call_arguments.delta",
                "item_id": item["id"],
                "output_index": 1 + index,
                "delta": call.arguments or "{}",
            },
            {
                "type": "response.function_call_arguments.done",
                "item_id": item["id"],
                "output_index": 1 + index,
                "arguments": call.arguments or "{}",
            },
            {"type": "response.output_item.done", "output_index": 1 + index, "item": item},
        ]
        return [
            f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n".encode()
            for event in events
        ]
    # messages：文本块占 index 0，工具块从 1 开始
    block = 1 + index
    events = [
        {
            "type": "content_block_start",
            "index": block,
            "content_block": {
                "type": "tool_use",
                "id": call.tool_call_id,
                "name": call.tool_name,
                "input": {},
            },
        },
        {
            "type": "content_block_delta",
            "index": block,
            "delta": {"type": "input_json_delta", "partial_json": call.arguments or "{}"},
        },
        {"type": "content_block_stop", "index": block},
    ]
    return [
        f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n".encode()
        for event in events
    ]


def _function_item(call: IssuedToolCall, index: int) -> dict[str, Any]:
    return {
        "type": "function_call",
        "id": f"fc_{call.tool_call_id}",
        "call_id": call.tool_call_id,
        "name": call.tool_name,
        "arguments": call.arguments or "{}",
        "status": "completed",
        "output_index": 1 + index,
    }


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


def _sse_head() -> bytes:
    """流式响应头：`Connection: close` 让调用方读到 EOF 就收尾，不必依赖 chunked。"""
    return (
        "HTTP/1.1 200 OK\r\n"
        "Content-Type: text/event-stream; charset=utf-8\r\n"
        "Cache-Control: no-store\r\n"
        "X-Accel-Buffering: no\r\n"
        "Connection: close\r\n\r\n"
    ).encode("latin-1")


async def _write_raw(writer: asyncio.StreamWriter, raw: bytes) -> None:
    writer.write(raw)
    await writer.drain()


_REASON = {
    200: "OK",
    400: "Bad Request",
    401: "Unauthorized",
    404: "Not Found",
    405: "Method Not Allowed",
    409: "Conflict",
    413: "Payload Too Large",
    502: "Bad Gateway",
    503: "Service Unavailable",
    504: "Gateway Timeout",
}


def _complete_body(
    wire: str, text: str, finish_reason: str, tool_calls: list[IssuedToolCall] | None = None
) -> dict[str, Any]:
    calls = tool_calls or []
    if wire == "chat":
        message: dict[str, Any] = {"role": "assistant", "content": text or None}
        if calls:
            message["tool_calls"] = [
                {
                    "id": call.tool_call_id,
                    "type": "function",
                    "function": {"name": call.tool_name, "arguments": call.arguments or "{}"},
                }
                for call in calls
            ]
        return {
            "id": "chatcmpl-flux",
            "object": "chat.completion",
            "model": "flux",
            "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        }
    if wire == "responses":
        output: list[dict[str, Any]] = [
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text}],
            }
        ]
        output += [_function_item(call, index) for index, call in enumerate(calls)]
        return {
            "object": "response",
            "output": output,
            "status": "completed",
            "finish_reason": finish_reason,
        }
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    content += [
        {
            "type": "tool_use",
            "id": call.tool_call_id,
            "name": call.tool_name,
            "input": _tool_input(call),
        }
        for call in calls
    ]
    return {
        "type": "message",
        "role": "assistant",
        "content": content,
        "stop_reason": _stop_reason(finish_reason),
    }


def _tool_input(call: IssuedToolCall) -> dict[str, Any]:
    try:
        parsed = json.loads(call.arguments or "{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


__all__ = [
    "TRUSTED_TOOL_ID_PREFIX",
    "AdapterBinding",
    "AdapterScope",
    "IssuedToolCall",
    "LocalModelAdapter",
    "ToolCallError",
    "ToolCallLedger",
    "assert_channel_is_restricted",
    "build_restricted_channel",
]
