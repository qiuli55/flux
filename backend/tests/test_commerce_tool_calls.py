"""工具调用事件回传：云端 `tool_call_*` → 调用方协议增量（内置模型实施单 §8.3）。

云端事件与 SDK 协议不是一回事：

- `tool_call_delta` 是**参数分片**，没有受信 ID，只用于拼装，绝不能交给 SDK；
- `tool_call_ready` 才带云端绑定的 `tool_call_id`，此时参数完整，适配器把整条调用
  一次性翻成调用方协议的增量：chat 的 `tool_calls`、responses 的
  `function_call` 事件、messages 的 `tool_use` 块。

三条硬约束在这里逐条验证：

1. 同一 `tool_call_id` 只能生效一次（流重放不会让节点重复写文件）；
2. 跨 Run、工具名不符一律拒绝；
3. 工具结果续答用**新的**逻辑请求号，但仍在同一个 Run、同一份授权上限内。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import pytest

from flux.core.commerce.local_adapter import (
    AdapterScope,
    LocalModelAdapter,
    ToolCallError,
    ToolCallLedger,
)

#: 云端签发的受信工具调用号（B 的 `issue_tool_call` 用 `tc_` + 24 位十六进制）
TOOL_ID = "tc_0123456789abcdef01234567"
TOOL_NAME = "read_file"
ARGUMENTS = '{"path":"README.md"}'


def _scope(**overrides: Any) -> AdapterScope:
    values: dict[str, Any] = {
        "run_id": "run_tool_01",
        "task_id": "task_tool_01",
        "turn_id": "turn_tool_01",
        "client_message_id": "msg_tool_01",
        "model": "demo-code",
        "wire_api": "chat",
        "permission_mode": "normal",
        "offer_id": "offer_demo",
        "price_version": "pv_1",
        "selection_revision": 1,
        "content_commitment": "abc",
    }
    values.update(overrides)
    return AdapterScope(**values)


class _FakeClient:
    """只回放给定事件流的云端客户端替身（记录出站请求，便于断言契约字段）。"""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events
        self.payloads: list[dict[str, Any]] = []
        self.bodies: list[bytes | None] = []
        self.headers: list[dict[str, str]] = []

    def target_uri(self, path: str) -> str:
        return f"https://cloud.flux.test{path}"

    async def stream_inference(
        self,
        *,
        device_id: str,
        device_headers: dict[str, str],
        run_id: str,
        authorization_ref: str,
        payload: dict[str, Any],
        body: bytes | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        self.payloads.append(payload)
        self.bodies.append(body)
        self.headers.append(device_headers)
        for event in self.events:
            yield event


def _delta(arguments: str, **extra: Any) -> dict[str, Any]:
    return {"type": "tool_call_delta", "index": 0, "arguments_delta": arguments, **extra}


def _ready(**extra: Any) -> dict[str, Any]:
    return {
        "type": "tool_call_ready",
        "tool_call_id": TOOL_ID,
        "tool_name": TOOL_NAME,
        "index": 0,
        **extra,
    }


def _tool_events() -> list[dict[str, Any]]:
    return [
        {"type": "accepted", "logical_request_id": "req_1", "step_index": 1},
        {"type": "text_delta", "text": "我先读一下说明。"},
        _delta('{"path":'),
        _delta('"README.md"}'),
        _ready(),
        {"type": "completed", "finish_reason": "stop"},
    ]


async def _post(binding, path: str, body: dict[str, Any]) -> tuple[int, bytes]:
    """打本机适配器，返回 (状态码, 正文)。流式与普通 JSON 都按原始字节读。"""
    import httpx

    async with (
        httpx.AsyncClient(trust_env=False) as http,
        http.stream(
            "POST",
            f"{binding.base_url}{path.removeprefix('/v1')}",
            headers={"Authorization": f"Bearer {binding.api_key}"},
            json=body,
        ) as response,
    ):
        payload = b"".join([chunk async for chunk in response.aiter_raw()])
        return response.status_code, payload


def _frames(raw: bytes) -> list[dict[str, Any]]:
    """把 SSE 帧解成 JSON（跳过 `[DONE]` 与 `done` 事件）。"""
    out: list[dict[str, Any]] = []
    for block in raw.split(b"\n\n"):
        for line in block.splitlines():
            if not line.startswith(b"data:"):
                continue
            text = line[5:].strip().decode()
            if not text or text == "[DONE]":
                continue
            try:
                out.append(json.loads(text))
            except ValueError:
                continue
    return out


# ---------------------------------------------------------------- 账本单元用例


def test_fragments_are_only_assembled_not_issued() -> None:
    """分片只拼装：没有 ready 之前，账本里没有任何可下发的调用。"""
    ledger = ToolCallLedger()
    ledger.record_delta(_delta('{"path":'))
    ledger.record_delta(_delta('"README.md"}'))
    assert ledger.issued == {}
    assert ledger.assembled(_ready()) == ARGUMENTS


def test_ready_requires_trusted_id_and_complete_arguments() -> None:
    ledger = ToolCallLedger()
    with pytest.raises(ToolCallError) as exc:
        ledger.mark_ready({"type": "tool_call_ready", "tool_name": TOOL_NAME}, run_id="run_x")
    assert exc.value.code == "tool_call_id_missing"

    with pytest.raises(ToolCallError) as exc:
        ledger.mark_ready({"type": "tool_call_ready", "tool_call_id": TOOL_ID}, run_id="run_x")
    assert exc.value.code == "tool_name_missing"


def test_ready_is_idempotent_but_issued_once() -> None:
    """同一 `tool_call_id` 的重复 ready 返回 None（流重放不重复生效）。"""
    ledger = ToolCallLedger()
    ledger.record_delta(_delta('{"path":'))
    ledger.record_delta(_delta('"README.md"}'))
    first = ledger.mark_ready(_ready(), run_id="run_tool_01")
    assert first is not None
    assert first.arguments == ARGUMENTS
    assert ledger.mark_ready(_ready(), run_id="run_tool_01") is None
    assert list(ledger.issued) == [TOOL_ID]


def test_consume_is_single_use() -> None:
    ledger = ToolCallLedger()
    ledger.mark_ready(_ready(), run_id="run_tool_01")
    ledger.consume(TOOL_ID, run_id="run_tool_01", tool_name=TOOL_NAME)
    with pytest.raises(ToolCallError) as exc:
        ledger.consume(TOOL_ID, run_id="run_tool_01", tool_name=TOOL_NAME)
    assert exc.value.code == "tool_call_replayed"


def test_consume_rejects_foreign_run_and_wrong_tool() -> None:
    ledger = ToolCallLedger()
    ledger.mark_ready(_ready(), run_id="run_tool_01")
    with pytest.raises(ToolCallError) as exc:
        ledger.consume(TOOL_ID, run_id="run_other", tool_name=TOOL_NAME)
    assert exc.value.code == "tool_call_foreign_run"
    with pytest.raises(ToolCallError) as exc:
        ledger.consume(TOOL_ID, run_id="run_tool_01", tool_name="write_file")
    assert exc.value.code == "tool_call_name_mismatch"
    # 被拒的两次都没有消耗掉这条 ID
    assert ledger.consume(TOOL_ID, run_id="run_tool_01", tool_name=TOOL_NAME).tool_name == TOOL_NAME


def test_consume_rejects_unknown_id() -> None:
    ledger = ToolCallLedger()
    with pytest.raises(ToolCallError) as exc:
        ledger.consume("tc_unknown", run_id="run_tool_01")
    assert exc.value.code == "tool_call_unknown"


# ---------------------------------------------------------------- chat 协议


def test_chat_stream_emits_tool_calls_chunk_after_ready() -> None:
    """chat：参数分片期间不出现 `tool_calls`，ready 之后才整条下发。"""
    client = _FakeClient(_tool_events())

    async def _run() -> tuple[list[dict[str, Any]], dict[str, Any]]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(),
            authorization_ref="auth_tool",
        )
        binding = await adapter.open()
        try:
            status, raw = await _post(
                binding,
                "/v1/chat/completions",
                {
                    "model": "demo-code",
                    "messages": [{"role": "user", "content": "读一下说明"}],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": TOOL_NAME,
                                "parameters": {"type": "object", "properties": {}},
                            },
                        }
                    ],
                    "stream": True,
                },
            )
        finally:
            await adapter.close()
        assert status == 200, raw[:200]
        return _frames(raw), client.payloads[0]

    frames, payload = asyncio.run(_run())
    tool_frames = [
        frame
        for frame in frames
        if frame.get("choices", [{}])[0].get("delta", {}).get("tool_calls")
    ]
    assert len(tool_frames) == 1
    call = tool_frames[0]["choices"][0]["delta"]["tool_calls"][0]
    assert call["id"] == TOOL_ID
    assert call["function"] == {"name": TOOL_NAME, "arguments": ARGUMENTS}
    # 结束原因改成 tool_calls，SDK 才知道要执行工具
    assert frames[-1]["choices"][0]["finish_reason"] == "tool_calls"
    # 出站契约：工具定义压成 `name` + `input_schema`（云端白名单字段）
    assert payload["tools"] == [
        {"name": TOOL_NAME, "input_schema": {"type": "object", "properties": {}}}
    ]
    assert payload["kind"] == "initial"
    assert payload["parent_step_id"] is None


def test_chat_non_stream_body_carries_tool_calls() -> None:
    """非流式：`choices[0].message.tool_calls` 带完整参数。"""
    client = _FakeClient(_tool_events())

    async def _run() -> dict[str, Any]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(),
            authorization_ref="auth_tool",
        )
        binding = await adapter.open()
        try:
            status, raw = await _post(
                binding,
                "/v1/chat/completions",
                {
                    "messages": [{"role": "user", "content": "读一下说明"}],
                    "stream": False,
                },
            )
        finally:
            await adapter.close()
        assert status == 200, raw[:200]
        return json.loads(raw)

    body = asyncio.run(_run())
    message = body["choices"][0]["message"]
    assert message["tool_calls"][0]["id"] == TOOL_ID
    assert body["choices"][0]["finish_reason"] == "tool_calls"


def test_tool_result_continues_with_new_logical_request_id() -> None:
    """工具结果续答：新逻辑请求号、`tool_continue`、`parent_step_id` 指回上一步。"""
    client = _FakeClient(_tool_events())

    async def _run() -> list[dict[str, Any]]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(),
            authorization_ref="auth_tool",
        )
        binding = await adapter.open()
        try:
            await _post(
                binding,
                "/v1/chat/completions",
                {"messages": [{"role": "user", "content": "读一下说明"}], "stream": True},
            )
            await _post(
                binding,
                "/v1/chat/completions",
                {
                    "messages": [
                        {"role": "user", "content": "读一下说明"},
                        {"role": "assistant", "content": "我先读一下说明。"},
                        {"role": "tool", "tool_call_id": TOOL_ID, "content": "# README"},
                    ],
                    "stream": True,
                },
            )
        finally:
            await adapter.close()
        return client.payloads

    first, second = asyncio.run(_run())
    assert first["logical_request_id"] != second["logical_request_id"]
    assert second["kind"] == "tool_continue"
    assert second["step_index"] == 2
    assert second["parent_step_id"] == first["logical_request_id"]
    # 工具结果带上受信 ID 与工具名，云端据此核销
    assert second["input"]["tool_results"] == [
        {"tool_call_id": TOOL_ID, "output": "# README", "is_error": False, "name": TOOL_NAME}
    ]


def test_repeated_tool_result_is_rejected_without_dispatch() -> None:
    """同一 `tool_call_id` 的结果只能核销一次；第二次不出站、不花钱。"""
    client = _FakeClient(_tool_events())

    async def _run() -> tuple[int, int, list[dict[str, Any]]]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(),
            authorization_ref="auth_tool",
        )
        binding = await adapter.open()
        messages = [
            {"role": "user", "content": "读一下说明"},
            {"role": "tool", "tool_call_id": TOOL_ID, "content": "# README"},
        ]
        try:
            await _post(
                binding, "/v1/chat/completions", {"messages": [{"role": "user", "content": "x"}]}
            )
            first, _ = await _post(binding, "/v1/chat/completions", {"messages": messages})
            second, second_body = await _post(
                binding, "/v1/chat/completions", {"messages": messages}
            )
        finally:
            await adapter.close()
        assert b"tool_call_replayed" in second_body
        return first, second, client.payloads

    first_status, second_status, payloads = asyncio.run(_run())
    assert first_status == 200
    assert second_status == 409
    # 三次请求里只有两次真正出站（首步 + 首次续答）
    assert len(payloads) == 2


def test_foreign_run_tool_id_is_rejected() -> None:
    """跨 Run 的 `tool_call_id` 直接拒绝，不出站。"""
    client = _FakeClient([])

    async def _run() -> tuple[int, list[dict[str, Any]]]:
        ledger_owner = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(run_id="run_tool_01"),
            authorization_ref="auth_tool",
        )
        ledger_owner.tool_calls.mark_ready(_ready(), run_id="run_tool_01")
        other = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(run_id="run_tool_02"),
            authorization_ref="auth_tool",
        )
        binding = await other.open()
        try:
            status, raw = await _post(
                binding,
                "/v1/chat/completions",
                {
                    "messages": [
                        {"role": "user", "content": "x"},
                        {"role": "tool", "tool_call_id": TOOL_ID, "content": "out"},
                    ]
                },
            )
        finally:
            await other.close()
            await ledger_owner.close()
        assert b"tool_call_unknown" in raw
        return status, client.payloads

    status, payloads = asyncio.run(_run())
    assert status == 409
    assert payloads == []


def test_wrong_tool_name_in_result_is_rejected() -> None:
    client = _FakeClient([])

    async def _run() -> tuple[int, list[dict[str, Any]]]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(),
            authorization_ref="auth_tool",
        )
        adapter.tool_calls.mark_ready(_ready(), run_id="run_tool_01")
        binding = await adapter.open()
        try:
            status, raw = await _post(
                binding,
                "/v1/chat/completions",
                {
                    "messages": [
                        {"role": "user", "content": "x"},
                        {
                            "role": "tool",
                            "tool_call_id": TOOL_ID,
                            "name": "write_file",
                            "content": "out",
                        },
                    ]
                },
            )
        finally:
            await adapter.close()
        assert b"tool_call_name_mismatch" in raw
        return status, client.payloads

    status, payloads = asyncio.run(_run())
    assert status == 409
    assert payloads == []


# ---------------------------------------------------------------- responses 协议


def test_responses_stream_emits_function_call_events() -> None:
    """responses：`output_item.added` → `function_call_arguments.delta/done` → `done`。"""
    client = _FakeClient(_tool_events())

    async def _run() -> list[dict[str, Any]]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(wire_api="responses"),
            authorization_ref="auth_tool",
        )
        binding = await adapter.open()
        try:
            status, raw = await _post(
                binding,
                "/v1/responses",
                {"input": "读一下说明", "stream": True},
            )
        finally:
            await adapter.close()
        assert status == 200, raw[:200]
        return _frames(raw)

    frames = asyncio.run(_run())
    types = [frame.get("type") for frame in frames]
    assert "response.output_item.added" in types
    assert "response.function_call_arguments.delta" in types
    assert "response.function_call_arguments.done" in types
    done = next(frame for frame in frames if frame.get("type") == "response.completed")
    assert done["finish_reason"] == "tool_calls"
    added = next(frame for frame in frames if frame["type"] == "response.output_item.added")
    assert added["item"]["type"] == "function_call"
    assert added["item"]["call_id"] == TOOL_ID
    assert added["item"]["name"] == TOOL_NAME
    args_done = next(
        frame for frame in frames if frame["type"] == "response.function_call_arguments.done"
    )
    assert args_done["arguments"] == ARGUMENTS


# ---------------------------------------------------------------- messages 协议


def test_messages_stream_emits_tool_use_block() -> None:
    """messages：`content_block_start(tool_use)` → `input_json_delta` → `content_block_stop`。"""
    client = _FakeClient(_tool_events())

    async def _run() -> list[dict[str, Any]]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(wire_api="messages"),
            authorization_ref="auth_tool",
        )
        binding = await adapter.open()
        try:
            status, raw = await _post(
                binding,
                "/v1/messages",
                {"messages": [{"role": "user", "content": "读一下说明"}], "stream": True},
            )
        finally:
            await adapter.close()
        assert status == 200, raw[:200]
        return _frames(raw)

    frames = asyncio.run(_run())
    start = next(frame for frame in frames if frame.get("type") == "content_block_start")
    assert start["content_block"] == {
        "type": "tool_use",
        "id": TOOL_ID,
        "name": TOOL_NAME,
        "input": {},
    }
    delta = next(
        frame
        for frame in frames
        if frame.get("type") == "content_block_delta"
        and frame.get("delta", {}).get("type") == "input_json_delta"
    )
    assert delta["delta"] == {"type": "input_json_delta", "partial_json": ARGUMENTS}
    stop = next(frame for frame in frames if frame.get("type") == "message_stop")
    assert stop == {"type": "message_stop", "stop_reason": "tool_use"}


def test_invalid_arguments_are_not_issued() -> None:
    """参数不是 JSON 对象时不下发：宁可少一次工具调用，也不给 SDK 半截参数。"""
    client = _FakeClient([_delta('{"path":'), _ready(), {"type": "completed"}])

    async def _run() -> list[dict[str, Any]]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(),
            authorization_ref="auth_tool",
        )
        binding = await adapter.open()
        try:
            status, raw = await _post(
                binding,
                "/v1/chat/completions",
                {"messages": [{"role": "user", "content": "x"}], "stream": True},
            )
        finally:
            await adapter.close()
        assert status == 200, raw[:200]
        return _frames(raw)

    frames = asyncio.run(_run())
    assert not any(
        frame.get("choices", [{}])[0].get("delta", {}).get("tool_calls") for frame in frames
    )


def _device_key():
    from flux.core.commerce.device_keys import DeviceKey

    return DeviceKey(device_id="dev_tool", key_id="k1", secret=bytes(range(1, 33)))


# ---------------------------------------------------------------- 云端 SSE 解析


def test_cloud_sse_envelope_is_flattened_and_deduped() -> None:
    """B 的帧是 `event:` + `data:{gateway_request_id,seq,data}`：摊平并按 seq 去重。"""
    from flux.cloud.commerce import _iter_sse_events

    class _Response:
        def __init__(self, lines: list[str]) -> None:
            self._lines = lines

        async def aiter_lines(self):
            for line in self._lines:
                yield line

    lines = [
        "event: tool_call_delta",
        'data: {"gateway_request_id":"gwr_1","seq":2,'
        '"data":{"index":0,"arguments_delta":"{\\"path\\":"}}',
        "",
        # 重连补发：同一 (gateway_request_id, seq) 不能再追加一次
        "event: tool_call_delta",
        'data: {"gateway_request_id":"gwr_1","seq":2,'
        '"data":{"index":0,"arguments_delta":"{\\"path\\":"}}',
        "",
        "event: tool_call_ready",
        'data: {"gateway_request_id":"gwr_1","seq":3,'
        f'"data":{{"tool_call_id":"{TOOL_ID}","tool_name":"{TOOL_NAME}","step_index":1}}}}',
        "",
        "data: [DONE]",
    ]

    async def _run() -> list[dict[str, Any]]:
        return [event async for event in _iter_sse_events(_Response(lines))]

    events = asyncio.run(_run())
    assert [event["type"] for event in events] == ["tool_call_delta", "tool_call_ready"]
    assert events[0]["arguments_delta"] == '{"path":'
    assert events[1]["tool_call_id"] == TOOL_ID
    assert events[1]["tool_name"] == TOOL_NAME


def test_inference_headers_carry_grant_ref_not_short_lived_ref() -> None:
    """`x-flux-grant` 放用户授权引用，短期兑换引用只走业务头。"""
    from flux.core.commerce.device_keys import GRANT_HEADER, LOGICAL_ID_HEADER

    client = _FakeClient([])

    async def _run() -> dict[str, str]:
        adapter = LocalModelAdapter(
            client=client,  # type: ignore[arg-type]
            device_key=_device_key(),
            scope=_scope(),
            authorization_ref="auth_short_lived",
            grant_ref="grant_user_ref",
        )
        binding = await adapter.open()
        try:
            await _post(
                binding,
                "/v1/chat/completions",
                {"messages": [{"role": "user", "content": "x"}], "stream": True},
            )
        finally:
            await adapter.close()
        return client.headers[0]

    headers = asyncio.run(_run())
    assert headers[GRANT_HEADER] == "grant_user_ref"
    assert "Signature" in headers
    assert headers["Content-Digest"].startswith("sha-256=:")
    # 签名覆盖的逻辑请求号与正文里的逻辑请求号一致
    from flux.core.commerce.device_keys import parse_signature_input

    params = parse_signature_input(headers["Signature-Input"])
    assert params["alg"] == "ed25519"
    assert headers[LOGICAL_ID_HEADER] == client.payloads[0]["logical_request_id"]


@pytest.mark.parametrize("wire", ["responses", "messages", "chat"])
@pytest.mark.parametrize("terminal", [None, "failed", "cancelled"])
def test_stream_error_and_native_inputs(wire: str, terminal: str | None) -> None:
    events = [{"type": "text_delta", "text": "partial"}]
    if terminal:
        events.append({"type": terminal})
    client = _FakeClient(events)

    async def run():
        adapter = LocalModelAdapter(
            client=client,
            device_key=_device_key(),
            scope=_scope(wire_api=wire),
            authorization_ref="auth_tool",
        )
        binding = await adapter.open()
        try:
            path = "/v1/" + ("chat/completions" if wire == "chat" else wire)
            if wire == "responses":
                body = {
                    "input": [
                        {"role": "user", "content": [{"type": "input_text", "text": "hello"}]},
                        {"type": "function_call_output", "call_id": "old", "output": "ok"},
                    ]
                }
            elif wire == "messages":
                body = {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": "hello"},
                                {"type": "tool_result", "tool_use_id": "old", "content": "ok"},
                            ],
                        }
                    ]
                }
            else:
                body = {
                    "messages": [
                        {"role": "user", "content": "hello"},
                        {"role": "tool", "tool_call_id": "old", "content": "ok"},
                    ]
                }
            status, raw = await _post(binding, path, {**body, "stream": True})
            assert status == 200
            assert "error" in str(raw) and "completed" not in str(raw)
            assert "message_stop" not in str(raw) and "[DONE]" not in str(raw)
            sent = client.payloads[0]["input"]
            assert sent["current_user"] == "hello"
            assert sent["tool_results"] == [
                {"tool_call_id": "old", "output": "ok", "is_error": False}
            ]
            status, _ = await _post(binding, path, {**body, "stream": False})
            assert status == 502
        finally:
            await adapter.close()

    asyncio.run(run())


@pytest.mark.parametrize("complete", [True, False])
def test_personal_gateway_stream(tmp_path, monkeypatch, complete: bool) -> None:
    from types import SimpleNamespace

    import httpx

    from flux.core.commerce import personal

    credentials = tmp_path / "credentials"
    credentials.write_text("FLUX_DEVICE_ID=test-device\nFLUX_DEVICE_TOKEN=device-ticket\n")
    config = SimpleNamespace(
        device_credentials_path=credentials, cloud_base_url="https://account.test"
    )
    seen = []

    def reply(request):
        assert request.url.path == "/api/devices/test-device/newapi/chat"
        assert request.headers["authorization"] == "Bearer device-ticket"
        assert request.headers["x-flux-permit"] == "na_test"
        assert request.headers["x-flux-message"] == "msg_tool_01"
        seen.append(request)
        stream = b'data: {"choices":[{"delta":{"content":"test"}}]}\n\n'
        if complete:
            stream += b'data: {"choices":[{"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=stream)

    def client(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(reply), **kwargs)

    monkeypatch.setattr(
        personal, "httpx", SimpleNamespace(AsyncClient=client, HTTPError=httpx.HTTPError)
    )

    async def run():
        adapter = personal.PersonalAdapter(
            settings=config,
            client=_FakeClient([]),
            device_key=_device_key(),
            scope=_scope(),
            authorization_ref="na_test",
        )
        binding = await adapter.open()
        try:
            status, raw = await _post(
                binding,
                "/v1/chat/completions",
                {"model": "demo-code", "stream": True, "messages": []},
            )
            assert status == 200
            assert (b"[DONE]" in raw) == complete
            assert (b"interrupted" in raw) != complete
            assert b"device-ticket" not in raw and b"na_test" not in raw
            assert len(seen) == 1
        finally:
            await adapter.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    "wire,path,header,terminal",
    [
        ("messages", "/v1/messages", "x-api-key", {"type": "message_stop"}),
        ("responses", "/responses", "authorization", {"type": "response.completed"}),
        (
            "gemini",
            "/v1beta/models/demo-code:streamGenerateContent?alt=sse",
            "x-goog-api-key",
            {"candidates": [{"finishReason": "STOP"}]},
        ),
    ],
)
@pytest.mark.parametrize("complete", [True, False])
def test_personal_native_stream(tmp_path, monkeypatch, wire, path, header, terminal, complete):
    from types import SimpleNamespace

    import httpx

    from flux.core.commerce import personal

    config = SimpleNamespace(
        device_credentials_path=tmp_path / "cred", cloud_base_url="https://account.test"
    )
    config.device_credentials_path.write_text(
        "FLUX_DEVICE_ID=test-device\nFLUX_DEVICE_TOKEN=device-ticket\n"
    )

    def reply(request):
        assert request.headers["x-flux-wire"] == wire
        assert json.loads(request.content)["model"] == "demo-code"
        data = json.dumps(terminal) if complete else '{"type":"ping"}'
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=f"data: {data}\n\n".encode()
        )

    monkeypatch.setattr(
        personal,
        "httpx",
        SimpleNamespace(
            AsyncClient=lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(reply), **kw),
            HTTPError=httpx.HTTPError,
        ),
    )

    async def run():
        adapter = personal.PersonalAdapter(
            settings=config,
            client=_FakeClient([]),
            device_key=_device_key(),
            scope=_scope(wire_api=wire),
            authorization_ref="na_test",
        )
        binding = await adapter.open()
        try:
            async with httpx.AsyncClient(trust_env=False) as client:
                headers = {
                    header: ("Bearer " if header == "authorization" else "") + binding.api_key
                }
                body = (
                    {"contents": []}
                    if wire == "gemini"
                    else {"model": "demo-code", "stream": True, "messages": []}
                )
                assert (
                    await client.post(
                        binding.base_url + "/chat/completions", headers=headers, json=body
                    )
                ).status_code == 404
                response = await client.post(binding.base_url + path, headers=headers, json=body)
                assert response.status_code == 200
                assert ("interrupted" in response.text) != complete
                if complete:
                    assert json.dumps(terminal) in response.text
        finally:
            await adapter.close()

    asyncio.run(run())


def test_personal_runtime_catalog(monkeypatch):
    from types import SimpleNamespace

    from flux.core.commerce import personal
    from flux.core.commerce.service import CommerceService

    async def catalog(_):
        return [{"model_id": "DeepSeek-V4-Pro"}, {"model_id": "alternate"}]

    config = SimpleNamespace(
        commerce_personal_gateway=True, dsh_enabled=True, sdk_enabled_runtimes="*"
    )
    service = CommerceService(config, client=SimpleNamespace(mock=False))
    monkeypatch.setattr(service, "flux_available", lambda: True)
    monkeypatch.setattr(personal, "personal_catalog", catalog)
    for runtime, wire in {
        "dsh": "chat",
        "opencode": "chat",
        "copilot": "chat",
        "antigravity": "gemini",
        "gemini": "gemini",
        "claude-code": "messages",
        "codex": "responses",
    }.items():
        offers = asyncio.run(service.offers(runtime, "normal"))
        assert len(offers) == (1 if runtime == "dsh" else 2)
        assert all(o["wire_api"] == wire for o in offers)
        assert not asyncio.run(service.offers(runtime, "plan"))
    config.dsh_enabled = False
    config.sdk_enabled_runtimes = "codex"
    for runtime in ("cursor", "dsh", "copilot", "unknown"):
        assert not asyncio.run(service.offers(runtime, "normal"))


def test_domestic_catalog_and_launch_routing(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from flux.core.commerce.personal import is_domestic_model
    from flux.core.commerce.service import CommerceService

    async def catalog(_):
        return [
            {"model_id": "DeepSeek-V4-Pro", "offer_id": "na_deep", "price_version": "v1"},
            {"model_id": "GLM-5.3", "offer_id": "na_glm", "price_version": "v1"},
            {"model_id": "Kimi-K3", "offer_id": "na_kimi", "price_version": "v1"},
            {"model_id": "Qwen3.8-Flash", "offer_id": "na_qwen", "price_version": "v1"},
            {"model_id": "claude-opus-4-8", "offer_id": "na_claude", "price_version": "v1"},
            {"model_id": "gpt-6.3-astra", "offer_id": "na_gpt", "price_version": "v1"},
        ]

    config = SimpleNamespace(
        commerce_personal_gateway=True,
        dsh_enabled=True,
        sdk_enabled_runtimes="dsh",
        device_credentials_file=str(tmp_path / "device.json"),
    )
    service = CommerceService(config, client=SimpleNamespace(mock=False))
    monkeypatch.setattr(service, "flux_available", lambda: True)
    monkeypatch.setattr("flux.core.commerce.personal.personal_catalog", catalog)
    offers = asyncio.run(service.offers("dsh", "normal"))
    assert [offer["model_id"] for offer in offers] == [
        "DeepSeek-V4-Pro",
        "GLM-5.3",
        "Kimi-K3",
        "Qwen3.8-Flash",
    ]
    assert all(offer["wire_api"] == "chat" for offer in offers)
    assert not is_domestic_model("claude-opus-4-8")
    assert not is_domestic_model("gpt-6.3-astra")
    assert not is_domestic_model("deep-model")
