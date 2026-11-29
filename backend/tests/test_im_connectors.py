"""连接器 · 飞书官方长连接 / 个人微信官方 iLink。

全部使用假 HTTP / 假 WebSocket / 假平台客户端，不访问飞书或腾讯服务器；
断言里也不会出现真实密钥（测试值都是明显的假串）。
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import time
import uuid
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.container import Container
from flux.core.agent_runtime import platforms
from flux.core.event.bus import EventBus, Events
from flux.core.im.assistant import ImReply
from flux.core.im.feishu import (
    FeishuApiError,
    FeishuClient,
    FeishuImService,
    FeishuLongConnection,
    Frame,
    ack_frame,
    decode_frame,
    encode_frame,
    parse_message_event,
)
from flux.core.im.store import ImConnectorStore
from flux.core.im.wechat_ilink import (
    WechatApiError,
    WechatIlinkClient,
    WechatImService,
    WechatLoginManager,
    WechatPoller,
    WechatSessionExpired,
)
from flux.main import create_app

# ---------------------------------------------------------------- 夹具


class FakeAssistant:
    def __init__(self, *, text: str = "好的，收到。", duplicate: bool = False) -> None:
        self.text = text
        self.duplicate = duplicate
        self.calls: list[dict] = []

    async def respond(self, *, session_key, sender_id, message_id, text):  # noqa: ANN001
        self.calls.append(
            {
                "session_key": session_key,
                "sender_id": sender_id,
                "message_id": message_id,
                "text": text,
            }
        )
        # 真实 assistant 在判重时会回放上次回复；假实现保持一致。
        return ImReply(text=self.text, duplicate=self.duplicate)


class FakeFeishuClient:
    def __init__(self) -> None:
        self.validated = 0
        self.replies: list[tuple[str, str]] = []
        self.sent: list[tuple[str, str]] = []

    async def validate(self) -> None:
        self.validated += 1

    async def reply_text(self, message_id: str, text: str) -> None:
        self.replies.append((message_id, text))

    async def send_text(self, chat_id: str, text: str) -> None:
        self.sent.append((chat_id, text))

    async def aclose(self) -> None:
        return None


class FakeConnection:
    def __init__(self) -> None:
        self.running = False
        self.last_error = ""
        self.started = 0
        self.stopped = 0

    async def start(self) -> None:
        self.started += 1
        self.running = True

    async def stop(self) -> None:
        self.stopped += 1
        self.running = False

    async def aclose(self) -> None:
        await self.stop()


def _feishu_payload(
    *,
    chat_type: str = "p2p",
    text: str = "帮我看看进度",
    event_id: str = "evt-1",
    chat_id: str = "oc_chat_1",
    open_id: str = "ou_user_1",
) -> dict:
    return {
        "schema": "2.0",
        "header": {
            "event_id": event_id,
            "event_type": "im.message.receive_v1",
            "token": "verification-token",
            "app_id": "cli_test",
        },
        "event": {
            "sender": {"sender_id": {"open_id": open_id}},
            "message": {
                "message_id": f"om_{event_id}",
                "chat_id": chat_id,
                "chat_type": chat_type,
                "message_type": "text",
                "content": json.dumps({"text": text}, ensure_ascii=False),
            },
        },
    }


def _wechat_message(
    *,
    message_id: str = "1001",
    from_user_id: str = "wxid_owner",
    text: str = "现在做到哪了？",
    context_token: str = "ctx-token-1",
    group_id: str | None = None,
    message_type: int = 1,
) -> dict:
    item = {"type": 1, "text_item": {"text": text}}
    message = {
        "seq": 1,
        "message_id": message_id,
        "from_user_id": from_user_id,
        "to_user_id": "bot",
        "message_type": message_type,
        "message_state": 0,
        "context_token": context_token,
        "item_list": [item],
    }
    if group_id:
        message["group_id"] = group_id
    return message


class FakeWechatClient:
    def __init__(
        self,
        *,
        qr: list[dict] | None = None,
        statuses: list[dict] | None = None,
        updates: list[dict] | None = None,
    ) -> None:
        self.qr = list(qr or [])
        self.statuses = list(statuses or [])
        self.updates = list(updates or [])
        self.sent: list[dict] = []
        self.cursors: list[str] = []
        self.status_calls: list[str | None] = []
        self.base_urls: list[str | None] = []
        self.notify_started = 0
        self.notify_stopped = 0

    async def get_bot_qrcode(self) -> dict:
        return self.qr.pop(0) if self.qr else {"qrcode": "qr", "qrcode_img_content": "qr"}

    async def get_qrcode_status(self, qrcode, *, verify_code=None, base_url=None):  # noqa: ANN001
        self.status_calls.append(verify_code)
        self.base_urls.append(base_url)
        if not self.statuses:
            return {"status": "wait"}
        return self.statuses.pop(0)

    async def get_updates(self, *, token, cursor, base_url=None):  # noqa: ANN001
        self.cursors.append(cursor)
        if not self.updates:
            raise WechatSessionExpired("-14")
        item = self.updates.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def send_text(self, *, token, to_user_id, text, context_token, base_url=None):  # noqa: ANN001
        self.sent.append(
            {
                "token": token,
                "to_user_id": to_user_id,
                "text": text,
                "context_token": context_token,
            }
        )
        return {"ret": 0}

    async def notify_start(self, *, token, base_url=None):  # noqa: ANN001
        self.notify_started += 1

    async def notify_stop(self, *, token, base_url=None):  # noqa: ANN001
        self.notify_stopped += 1

    async def aclose(self) -> None:
        return None


def _seed_wechat(store: ImConnectorStore) -> None:
    store.update_wechat(
        bot_token="fake-bot-token",
        ilink_bot_id="fake-bot-id",
        baseurl="https://ilink.example",
        ilink_user_id="wxid_owner",
        get_updates_buf="",
        needs_reauth=False,
    )


# ---------------------------------------------------------------- 飞书


def test_feishu_frame_roundtrip_and_ack() -> None:
    frame = Frame(
        seq_id=9,
        log_id=3,
        service=7,
        method=1,
        headers={"type": "event", "message_id": "m-1", "trace_id": "t-1", "sum": "1", "seq": "0"},
        payload=b'{"schema":"2.0"}',
        payload_encoding="json",
    )
    decoded = decode_frame(encode_frame(frame))
    assert decoded.seq_id == 9
    assert decoded.service == 7
    assert decoded.method == 1
    assert decoded.headers["message_id"] == "m-1"
    assert decoded.payload == b'{"schema":"2.0"}'
    ack = decode_frame(encode_frame(ack_frame(decoded, 200)))
    assert json.loads(ack.payload) == {"code": 200}
    assert ack.headers["biz_rt"] == "0"


def test_feishu_long_connection_combines_split_frames() -> None:
    connection = FeishuLongConnection(app_id="cli_test", app_secret="secret")
    headers = {"type": "event", "message_id": "m-split", "trace_id": "t", "sum": "2"}
    first = Frame(method=1, headers={**headers, "seq": "0"}, payload=b'{"a":')
    second = Frame(method=1, headers={**headers, "seq": "1"}, payload=b"1}")
    assert connection._combined_payload(first) is None
    assert connection._combined_payload(second) == b'{"a":1}'


def test_feishu_parse_event_only_p2p_text() -> None:
    inbound = parse_message_event(_feishu_payload())
    assert inbound is not None
    assert inbound.is_p2p is True
    assert inbound.is_text is True
    assert inbound.text == "帮我看看进度"
    group = parse_message_event(_feishu_payload(chat_type="group"))
    assert group is not None and group.is_p2p is False
    assert parse_message_event({"header": {"event_type": "other"}}) is None


async def test_feishu_service_replies_only_to_p2p(tmp_path: Path) -> None:
    assistant = FakeAssistant()
    client = FakeFeishuClient()
    store = ImConnectorStore(tmp_path / "im.json")
    service = FeishuImService(
        app_id="cli_test",
        app_secret="secret",
        api_base="https://open.feishu.example",
        enabled=True,
        assistant=assistant,
        store=store,
        client=client,
        connection=FakeConnection(),
    )
    await service.handle_event(_feishu_payload(chat_type="group"))
    assert assistant.calls == []
    assert client.replies == []

    await service.handle_event(_feishu_payload(text="帮我看看进度"))
    assert len(assistant.calls) == 1
    assert assistant.calls[0]["session_key"] == "oc_chat_1"
    assert client.replies == [("om_evt-1", "好的，收到。")]

    # 同一 event_id 重投（典型场景：上次回复发送失败）：assistant 判重并回放上次回复，
    # 出站仍按「至少一次」再发一遍，避免用户永远收不到。
    assistant.duplicate = True
    await service.handle_event(_feishu_payload(text="帮我看看进度"))
    assert len(client.replies) == 2
    assert store.feishu()["chat_id"] == "oc_chat_1"


async def test_feishu_connect_without_credentials_explains_next_step(tmp_path: Path) -> None:
    service = FeishuImService(
        app_id=None,
        app_secret=None,
        api_base="https://open.feishu.example",
        enabled=True,
        assistant=FakeAssistant(),
        store=ImConnectorStore(tmp_path / "im.json"),
        client=FakeFeishuClient(),
        connection=FakeConnection(),
    )
    with pytest.raises(FeishuApiError) as excinfo:
        await service.connect()
    message = str(excinfo.value)
    assert "FLUX_FEISHU_IM_APP_ID" in message
    assert service.status()["configured"] is False
    assert service.status()["connected"] is False


async def test_feishu_connect_surfaces_authorization_failure(tmp_path: Path) -> None:
    class RejectingClient(FakeFeishuClient):
        async def validate(self) -> None:
            raise FeishuApiError("HTTP 401 code=10003 invalid app_secret")

    service = FeishuImService(
        app_id="cli_test",
        app_secret="wrong",
        api_base="https://open.feishu.example",
        enabled=True,
        assistant=FakeAssistant(),
        store=ImConnectorStore(tmp_path / "im.json"),
        client=RejectingClient(),
        connection=FakeConnection(),
    )
    with pytest.raises(FeishuApiError) as excinfo:
        await service.connect()
    message = str(excinfo.value)
    assert "应用授权校验失败" in message
    assert "已发布" in message
    assert "权限" in message


async def test_feishu_long_connection_receives_and_acks() -> None:
    received: list[dict] = []
    inbound: asyncio.Queue[bytes | None] = asyncio.Queue()
    sent: list[bytes] = []

    class FakeWS:
        async def recv(self):
            return await inbound.get()

        async def send(self, data: bytes) -> None:
            sent.append(data)

        async def close(self) -> None:
            await inbound.put(None)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/callback/ws/endpoint"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "URL": "wss://example.invalid/ws?service_id=42&device_id=d1",
                    "ClientConfig": {"PingInterval": 999},
                },
            },
        )

    async def ws_connect(url: str) -> FakeWS:
        assert "service_id=42" in url
        return FakeWS()

    async def on_event(payload: dict) -> None:
        received.append(payload)

    transport = httpx.MockTransport(handler)
    connection = FeishuLongConnection(
        app_id="cli_test",
        app_secret="secret",
        api_base="https://open.feishu.example",
        on_event=on_event,
        http_client=httpx.AsyncClient(transport=transport),
        ws_connect=ws_connect,
    )
    await connection.start()
    for _ in range(50):
        if connection.running:
            break
        await asyncio.sleep(0.01)
    assert connection.running is True

    payload = _feishu_payload()
    frame = Frame(
        service=42,
        method=1,
        headers={
            "type": "event",
            "message_id": "m-1",
            "trace_id": "t-1",
            "sum": "1",
            "seq": "0",
        },
        payload=json.dumps(payload).encode(),
    )
    await inbound.put(encode_frame(frame))
    # ack 先发、事件后台处理：两边都要等。
    for _ in range(50):
        if sent and received:
            break
        await asyncio.sleep(0.01)
    assert received == [payload]
    ack = decode_frame(sent[0])
    assert json.loads(ack.payload) == {"code": 200}
    await connection.stop()
    await connection.aclose()
    assert connection.running is False


def _event_frame(payload: dict, *, message_id: str = "m-1") -> Frame:
    return Frame(
        service=42,
        method=1,
        headers={
            "type": "event",
            "message_id": message_id,
            "trace_id": "t-1",
            "sum": "1",
            "seq": "0",
        },
        payload=json.dumps(payload).encode(),
    )


async def _start_fake_connection(
    on_event,
) -> tuple[FeishuLongConnection, asyncio.Queue[bytes | None], list[bytes]]:  # noqa: ANN001
    inbound: asyncio.Queue[bytes | None] = asyncio.Queue()
    sent: list[bytes] = []

    class FakeWS:
        async def recv(self):
            return await inbound.get()

        async def send(self, data: bytes) -> None:
            sent.append(data)

        async def close(self) -> None:
            await inbound.put(None)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/callback/ws/endpoint"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "URL": "wss://example.invalid/ws?service_id=42&device_id=d1",
                    "ClientConfig": {"PingInterval": 999},
                },
            },
        )

    async def ws_connect(url: str) -> FakeWS:
        return FakeWS()

    connection = FeishuLongConnection(
        app_id="cli_test",
        app_secret="secret",
        api_base="https://open.feishu.example",
        on_event=on_event,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        ws_connect=ws_connect,
    )
    await connection.start()
    for _ in range(50):
        if connection.running:
            break
        await asyncio.sleep(0.01)
    assert connection.running is True
    return connection, inbound, sent


async def _wait_until(predicate, *, attempts: int = 100) -> None:  # noqa: ANN001
    for _ in range(attempts):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("等待条件超时")


async def test_feishu_acks_before_event_handling_finishes() -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    async def on_event(payload: dict) -> None:
        started.set()
        await release.wait()
        finished.set()

    connection, inbound, sent = await _start_fake_connection(on_event)
    try:
        await inbound.put(encode_frame(_event_frame(_feishu_payload())))
        await _wait_until(lambda: bool(sent) and started.is_set())
        # handler 仍被门闩挡住时，ack 已经发出去了。
        assert not finished.is_set()
        ack = decode_frame(sent[0])
        assert json.loads(ack.payload) == {"code": 200}
        release.set()
        await _wait_until(finished.is_set)
    finally:
        await connection.stop()
        await connection.aclose()


async def test_feishu_handler_failure_does_not_kill_receive_loop() -> None:
    handled: list[dict] = []

    async def on_event(payload: dict) -> None:
        handled.append(payload)
        raise RuntimeError("处理失败")

    connection, inbound, sent = await _start_fake_connection(on_event)
    try:
        await inbound.put(encode_frame(_event_frame(_feishu_payload(event_id="evt-1"))))
        await inbound.put(
            encode_frame(_event_frame(_feishu_payload(event_id="evt-2"), message_id="m-2"))
        )
        await _wait_until(lambda: len(sent) >= 2 and len(handled) == 2)
        # 处理失败只记日志；接收循环继续给后续事件 ack。
        assert all(json.loads(decode_frame(item).payload) == {"code": 200} for item in sent)
        assert connection.running is True
    finally:
        await connection.stop()
        await connection.aclose()


async def test_feishu_notifications_stay_with_first_bound_chat(tmp_path: Path) -> None:
    client = FakeFeishuClient()
    assistant = FakeAssistant()
    store = ImConnectorStore(tmp_path / "im.json")
    service = FeishuImService(
        app_id="cli_test",
        app_secret="secret",
        api_base="https://open.feishu.example",
        enabled=True,
        assistant=assistant,
        store=store,
        client=client,
        connection=FakeConnection(),
    )
    await service.handle_event(_feishu_payload(event_id="evt-a", chat_id="oc_chat_a"))
    await service.handle_event(_feishu_payload(event_id="evt-b", chat_id="oc_chat_b"))
    # 同一发送者从另一个 chat 继续说话仍会处理，但通知目标不能被他抢走。
    assert len(assistant.calls) == 2
    assert store.feishu()["chat_id"] == "oc_chat_a"
    assert store.feishu()["sender_open_id"] == "ou_user_1"
    assert await service.notify("任务已完成：示例") is True
    assert client.sent == [("oc_chat_a", "任务已完成：示例")]

    # 断开清空绑定后，可以重新固定一个新的首个单聊。
    store.clear_feishu()
    await service.handle_event(_feishu_payload(event_id="evt-c", chat_id="oc_chat_c"))
    assert store.feishu()["chat_id"] == "oc_chat_c"
    assert store.feishu()["sender_open_id"] == "ou_user_1"


async def test_feishu_rejects_second_sender_without_whitelist(tmp_path: Path) -> None:
    client = FakeFeishuClient()
    assistant = FakeAssistant()
    store = ImConnectorStore(tmp_path / "im.json")
    service = FeishuImService(
        app_id="cli_test",
        app_secret="secret",
        api_base="https://open.feishu.example",
        enabled=True,
        assistant=assistant,
        store=store,
        client=client,
        connection=FakeConnection(),
    )
    await service.handle_event(
        _feishu_payload(event_id="evt-a", chat_id="oc_chat_a", open_id="ou_user_a", text="我是 A")
    )
    await service.handle_event(
        _feishu_payload(event_id="evt-b", chat_id="oc_chat_b", open_id="ou_user_b", text="我是 B")
    )
    # B 被拒绝：不调模型、不回复、不改写绑定。
    assert len(assistant.calls) == 1
    assert assistant.calls[0]["sender_id"] == "ou_user_a"
    assert client.replies == [("om_evt-a", "好的，收到。")]
    state = store.feishu()
    assert state["chat_id"] == "oc_chat_a"
    assert state["sender_open_id"] == "ou_user_a"

    # 通知只发给已锁定的 A 的单聊，B 收不到。
    assert await service.notify("任务已完成：示例") is True
    assert client.sent == [("oc_chat_a", "任务已完成：示例")]

    # 显式断开后才允许新的首位发送者重新绑定。
    await service.disconnect()
    await service.handle_event(
        _feishu_payload(event_id="evt-c", chat_id="oc_chat_c", open_id="ou_user_c", text="我是 C")
    )
    assert store.feishu()["chat_id"] == "oc_chat_c"
    assert store.feishu()["sender_open_id"] == "ou_user_c"
    assert len(assistant.calls) == 2


async def test_feishu_whitelist_rejects_outsider_and_first_binder_wins(tmp_path: Path) -> None:
    client = FakeFeishuClient()
    assistant = FakeAssistant()
    store = ImConnectorStore(tmp_path / "im.json")
    service = FeishuImService(
        app_id="cli_test",
        app_secret="secret",
        api_base="https://open.feishu.example",
        enabled=True,
        assistant=assistant,
        store=store,
        client=client,
        connection=FakeConnection(),
        allow_open_ids={"ou_user_a", "ou_user_b"},
    )
    # 白名单外的发送者即使第一条开口，也不能绑定或触发模型。
    await service.handle_event(
        _feishu_payload(event_id="evt-x", chat_id="oc_chat_x", open_id="ou_user_x", text="我是 X")
    )
    assert store.feishu() == {}
    assert assistant.calls == []
    assert client.replies == []

    await service.handle_event(
        _feishu_payload(event_id="evt-a", chat_id="oc_chat_a", open_id="ou_user_a", text="我是 A")
    )
    # 同为白名单用户也不能覆盖首位绑定，更不能调模型。
    await service.handle_event(
        _feishu_payload(event_id="evt-b", chat_id="oc_chat_b", open_id="ou_user_b", text="我是 B")
    )
    assert len(assistant.calls) == 1
    assert assistant.calls[0]["sender_id"] == "ou_user_a"
    assert client.replies == [("om_evt-a", "好的，收到。")]
    state = store.feishu()
    assert state["chat_id"] == "oc_chat_a"
    assert state["sender_open_id"] == "ou_user_a"


def test_feishu_allow_open_ids_parses_separators(settings: Settings) -> None:
    configured = settings.model_copy(
        update={"feishu_im_allow_open_ids": " ou_a, ou_b;ou_c\n ou_d , "}
    )
    assert configured.feishu_allow_open_ids == {"ou_a", "ou_b", "ou_c", "ou_d"}
    assert settings.feishu_allow_open_ids == set()


def test_feishu_chunk_sum_has_upper_bound() -> None:
    connection = FeishuLongConnection(app_id="cli_test", app_secret="secret")
    frame = Frame(
        method=1,
        headers={"type": "event", "message_id": "m-huge", "sum": "100000", "seq": "0"},
        payload=b"{}",
    )
    # 异常 sum 不分配巨大缓冲，也不当作合法分片合并。
    assert connection._combined_payload(frame) is None
    assert connection._chunks == {}


def test_feishu_status_hides_internal_error(tmp_path: Path) -> None:
    connection = FakeConnection()
    connection.last_error = "RuntimeError: https://open.feishu.example secret=fake-app-secret"
    service = FeishuImService(
        app_id="cli_test",
        app_secret="secret",
        api_base="https://open.feishu.example",
        enabled=True,
        assistant=FakeAssistant(),
        store=ImConnectorStore(tmp_path / "im.json"),
        client=FakeFeishuClient(),
        connection=connection,
    )
    status = service.status()
    assert status["error"] == "飞书长连接异常，正在自动重试"
    assert "RuntimeError" not in json.dumps(status, ensure_ascii=False)
    assert "fake-app-secret" not in json.dumps(status, ensure_ascii=False)


def test_feishu_parse_event_requires_stable_ids() -> None:
    payload = _feishu_payload()
    del payload["header"]["event_id"]
    del payload["event"]["message"]["message_id"]
    assert parse_message_event(payload) is None

    no_chat = _feishu_payload()
    del no_chat["event"]["message"]["chat_id"]
    assert parse_message_event(no_chat) is None


def test_feishu_rejects_non_https_api_base() -> None:
    for base in ("http://open.feishu.example", "ws://open.feishu.example", "open.feishu.example"):
        with pytest.raises(FeishuApiError) as excinfo:
            FeishuClient(app_id="cli_test", app_secret="fake-app-secret-value", api_base=base)
        message = str(excinfo.value)
        assert "HTTPS" in message
        assert "fake-app-secret-value" not in message
        with pytest.raises(FeishuApiError):
            FeishuLongConnection(
                app_id="cli_test",
                app_secret="fake-app-secret-value",
                api_base=base,
            )


# ---------------------------------------------------------------- 微信登录


def _login_manager(tmp_path: Path, client: FakeWechatClient) -> WechatLoginManager:
    store = ImConnectorStore(tmp_path / "im.json")
    return WechatLoginManager(
        client=client,  # type: ignore[arg-type]
        store=store,
        auto_poll=False,
        qr_ttl_seconds=300,
    )


async def test_wechat_qr_login_and_confirm(tmp_path: Path) -> None:
    client = FakeWechatClient(
        qr=[
            {
                "qrcode": "qr-1",
                "qrcode_img_content": "https://weixin.example/bind/qr-1",
            }
        ],
        statuses=[
            {"status": "wait"},
            {"status": "scaned"},
            {
                "status": "confirmed",
                "bot_token": "fake-bot-token",
                "ilink_bot_id": "fake-bot-id",
                "baseurl": "https://ilinkai.weixin.qq.com",
                "ilink_user_id": "wxid_owner",
            },
        ],
    )
    manager = _login_manager(tmp_path, client)
    started = await manager.start_login()
    assert started["state"] == "pending"
    assert started["qrcode_matrix"]
    assert started["backup_url"] == "https://weixin.example/bind/qr-1"
    assert "qrcode" not in started  # 原始二维码值不返回给客户端

    assert (await manager.poll_once(started["login_id"]))["state"] == "pending"
    assert (await manager.poll_once(started["login_id"]))["state"] == "scaned"
    confirmed = await manager.poll_once(started["login_id"])
    assert confirmed["state"] == "confirmed"
    assert "context_token" in confirmed["message"]
    credentials = manager.store.wechat_credentials()
    assert credentials is not None
    assert credentials.bot_token == "fake-bot-token"
    assert credentials.ilink_user_id == "wxid_owner"
    assert credentials.baseurl == "https://ilinkai.weixin.qq.com"
    # 公开状态不包含 bot_token。
    assert "fake-bot-token" not in json.dumps(confirmed, ensure_ascii=False)


async def test_wechat_login_requires_mobile_code(tmp_path: Path) -> None:
    client = FakeWechatClient(
        qr=[{"qrcode": "qr-1", "qrcode_img_content": "https://weixin.example/qr-1"}],
        statuses=[{"status": "need_verifycode"}, {"status": "scaned"}],
    )
    manager = _login_manager(tmp_path, client)
    started = await manager.start_login()
    state = await manager.poll_once(started["login_id"])
    assert state["state"] == "need_verifycode"
    assert state["needs_verify_code"] is True

    manager.submit_verify_code(started["login_id"], "123456")
    state = await manager.poll_once(started["login_id"])
    assert state["state"] == "scaned"
    assert client.status_calls[-1] == "123456"


async def test_wechat_qr_expired_refreshes(tmp_path: Path) -> None:
    client = FakeWechatClient(
        qr=[
            {"qrcode": "qr-1", "qrcode_img_content": "https://weixin.example/qr-1"},
            {"qrcode": "qr-2", "qrcode_img_content": "https://weixin.example/qr-2"},
        ],
        statuses=[{"status": "expired"}],
    )
    manager = _login_manager(tmp_path, client)
    started = await manager.start_login()
    refreshed = await manager.poll_once(started["login_id"])
    assert refreshed["state"] == "pending"
    assert refreshed["backup_url"] == "https://weixin.example/qr-2"


async def test_wechat_binded_redirect_fails_clearly(tmp_path: Path) -> None:
    client = FakeWechatClient(
        qr=[{"qrcode": "qr-1", "qrcode_img_content": "https://weixin.example/qr-1"}],
        statuses=[{"status": "binded_redirect"}],
    )
    manager = _login_manager(tmp_path, client)
    started = await manager.start_login()
    failed = await manager.poll_once(started["login_id"])
    assert failed["state"] == "failed"
    assert "另一个后端" in failed["message"]


async def test_wechat_second_login_cancels_previous(tmp_path: Path) -> None:
    client = FakeWechatClient(
        qr=[
            {"qrcode": "qr-1", "qrcode_img_content": "https://weixin.example/qr-1"},
            {"qrcode": "qr-2", "qrcode_img_content": "https://weixin.example/qr-2"},
        ],
    )
    never = asyncio.Event()

    async def block(_seconds: float) -> None:
        await never.wait()

    manager = WechatLoginManager(
        client=client,  # type: ignore[arg-type]
        store=ImConnectorStore(tmp_path / "im.json"),
        auto_poll=True,
        qr_ttl_seconds=300,
        sleep=block,
    )
    first = await manager.start_login()
    first_task = manager._tasks[first["login_id"]]
    await asyncio.sleep(0)  # 让旧 poll 任务进入阻塞等待
    second = await manager.start_login()

    first_state = manager.status(first["login_id"])
    assert first_state is not None
    assert first_state["state"] == "cancelled"
    assert manager.latest()["login_id"] == second["login_id"]
    assert first_task.done()
    assert first["login_id"] not in manager._tasks

    # 新会话仍可正常轮询。
    client.statuses = [{"status": "scaned"}]
    state = await manager.poll_once(second["login_id"])
    assert state["state"] == "scaned"
    await manager.cancel_all()


async def test_wechat_login_allows_only_one_active_and_prunes_ended(
    tmp_path: Path,
) -> None:
    client = FakeWechatClient()
    manager = WechatLoginManager(
        client=client,  # type: ignore[arg-type]
        store=ImConnectorStore(tmp_path / "im.json"),
        auto_poll=False,
        qr_ttl_seconds=300,
    )
    login_ids: list[str] = []
    for _ in range(4):
        login_ids.append((await manager.start_login())["login_id"])
    # 同时只有一个活跃扫码；旧会话被取消但短暂保留供状态查询。
    assert sum(1 for login in manager._logins.values() if login.active) == 1
    assert manager.latest()["login_id"] == login_ids[-1]
    for old in login_ids[:-1]:
        state = manager.status(old)
        assert state is not None and state["state"] == "cancelled"

    # 已结束超过保留窗口的会话会在下一次 start 时被清理，避免字典无限增长。
    old_login = manager._logins[login_ids[-2]]
    old_login.ended_at = time.time() - 3600
    await manager.start_login()
    assert login_ids[-2] not in manager._logins
    assert login_ids[-1] in manager._logins
    await manager.cancel_all()


@pytest.mark.parametrize(
    "host",
    [
        "weixin.qq.com.evil.com",
        "evil.com",
        "http://ilinkai.weixin.qq.com",
        "https://weixin.qq.com.evil.com",
    ],
)
async def test_wechat_redirect_host_rejects_non_official_domains(tmp_path: Path, host: str) -> None:
    client = FakeWechatClient(
        qr=[
            {
                "qrcode": "raw-secret-qr-value",
                "qrcode_img_content": "https://weixin.example/qr-1",
            }
        ],
        statuses=[{"status": "scaned_but_redirect", "redirect_host": host}],
    )
    manager = _login_manager(tmp_path, client)
    started = await manager.start_login()
    failed = await manager.poll_once(started["login_id"])
    assert failed["state"] == "failed"
    assert "官方微信" in failed["message"]
    assert "raw-secret-qr-value" not in json.dumps(failed, ensure_ascii=False)


async def test_wechat_redirect_host_accepts_official_subdomain(tmp_path: Path) -> None:
    client = FakeWechatClient(
        qr=[{"qrcode": "qr-1", "qrcode_img_content": "https://weixin.example/qr-1"}],
        statuses=[
            {"status": "scaned_but_redirect", "redirect_host": "ilinkai.weixin.qq.com"},
            {"status": "scaned"},
        ],
    )
    manager = _login_manager(tmp_path, client)
    started = await manager.start_login()
    state = await manager.poll_once(started["login_id"])
    assert state["state"] == "scaned"
    await manager.poll_once(started["login_id"])
    assert client.base_urls[-1] == "https://ilinkai.weixin.qq.com"


@pytest.mark.parametrize(
    "baseurl",
    [
        "https://weixin.qq.com.evil.com",
        "https://evil.example",
        "http://ilinkai.weixin.qq.com",
    ],
)
async def test_wechat_confirm_rejects_non_official_baseurl(tmp_path: Path, baseurl: str) -> None:
    secret = "fake-bot-token-must-not-leak"
    client = FakeWechatClient(
        qr=[{"qrcode": "qr-1", "qrcode_img_content": "https://weixin.example/qr-1"}],
        statuses=[
            {
                "status": "confirmed",
                "bot_token": secret,
                "ilink_bot_id": "fake-bot-id",
                "baseurl": baseurl,
                "ilink_user_id": "wxid_owner",
            }
        ],
    )
    manager = _login_manager(tmp_path, client)
    started = await manager.start_login()
    failed = await manager.poll_once(started["login_id"])
    assert failed["state"] == "failed"
    assert "官方微信" in failed["message"]
    assert manager.store.wechat_credentials() is None
    assert secret not in json.dumps(failed, ensure_ascii=False)


# ---------------------------------------------------------------- 微信收发


async def test_wechat_poller_replies_with_exact_context_token(
    container: Container,
) -> None:
    store = container.im_connectors.store
    _seed_wechat(store)
    client = FakeWechatClient(
        updates=[
            {
                "ret": 0,
                "get_updates_buf": "cursor-2",
                "msgs": [_wechat_message(context_token="ctx-1")],
            }
        ]
    )
    poller = WechatPoller(
        client=client,  # type: ignore[arg-type]
        store=store,
        assistant=container.im_connectors.wechat.assistant,
    )
    assert await poller.poll_once() == "ok"
    assert client.sent
    assert client.sent[0]["context_token"] == "ctx-1"
    assert client.sent[0]["to_user_id"] == "wxid_owner"
    assert "[local-echo]" in client.sent[0]["text"]
    assert store.wechat()["get_updates_buf"] == "cursor-2"
    assert store.wechat()["last_context_token"] == "ctx-1"

    # 同一条消息重投（上次发送失败 / 崩溃在游标推进前）：assistant 幂等回放，
    # 出站按「至少一次」再发一遍，避免用户永远收不到。
    client.updates = [
        {
            "ret": 0,
            "get_updates_buf": "cursor-3",
            "msgs": [_wechat_message(context_token="ctx-1")],
        }
    ]
    assert await poller.poll_once() == "ok"
    assert len(client.sent) == 2
    assert client.sent[1]["context_token"] == "ctx-1"


async def test_wechat_poller_ignores_group_and_other_senders(
    container: Container,
) -> None:
    store = container.im_connectors.store
    _seed_wechat(store)
    client = FakeWechatClient(
        updates=[
            {
                "ret": 0,
                "get_updates_buf": "cursor-2",
                "msgs": [
                    _wechat_message(group_id="group-1", text="群消息"),
                    _wechat_message(from_user_id="wxid_stranger", text="陌生人"),
                    _wechat_message(message_type=2, text="机器人自己的消息"),
                ],
            }
        ]
    )
    poller = WechatPoller(
        client=client,  # type: ignore[arg-type]
        store=store,
        assistant=container.im_connectors.wechat.assistant,
    )
    assert await poller.poll_once() == "ok"
    assert client.sent == []


async def test_wechat_poller_skips_messages_without_stable_id(tmp_path: Path) -> None:
    store = ImConnectorStore(tmp_path / "im.json")
    _seed_wechat(store)
    bad = _wechat_message(context_token="ctx-1")
    bad.pop("message_id")
    bad.pop("seq")
    # 没有 message_id / client_id / seq / create_time_ms：不能用 "None-None" 去重。
    client = FakeWechatClient(
        updates=[
            {
                "ret": 0,
                "get_updates_buf": "cursor-2",
                "msgs": [bad, dict(bad)],
            }
        ]
    )
    assistant = FakeAssistant()
    poller = WechatPoller(client=client, store=store, assistant=assistant)  # type: ignore[arg-type]
    assert await poller.poll_once() == "ok"
    # 两条同样残缺的消息都被跳过，而不是第二条被恒定占位键吞掉。
    assert assistant.calls == []
    assert client.sent == []


async def test_wechat_poller_skips_poison_message_after_retry_limit(
    tmp_path: Path,
) -> None:
    store = ImConnectorStore(tmp_path / "im.json")
    _seed_wechat(store)
    poison = _wechat_message(message_id="poison-1", text="毒消息", context_token="ctx-p")
    good = _wechat_message(message_id="good-1", text="正常消息", context_token="ctx-g")
    responses = [
        {"ret": 0, "get_updates_buf": "cursor-1", "msgs": [poison, good]},
        {"ret": 0, "get_updates_buf": "cursor-2", "msgs": [poison, good]},
        {"ret": 0, "get_updates_buf": "cursor-3", "msgs": [poison, good]},
    ]
    client = FakeWechatClient(updates=list(responses))

    class PoisonAssistant(FakeAssistant):
        async def respond(self, *, session_key, sender_id, message_id, text):  # noqa: ANN001
            if text == "毒消息":
                raise RuntimeError("模型调用失败")
            return await super().respond(
                session_key=session_key,
                sender_id=sender_id,
                message_id=message_id,
                text=text,
            )

    assistant = PoisonAssistant()
    poller = WechatPoller(client=client, store=store, assistant=assistant)  # type: ignore[arg-type]

    # 未超限：返回 retry、暂停推进游标、退避时间递增，且不发送任何消息。
    assert await poller.poll_once() == "retry"
    assert poller.retry_delay == 2.0
    assert await poller.poll_once() == "retry"
    assert poller.retry_delay == 4.0
    assert store.wechat().get("get_updates_buf") in (None, "")
    assert client.sent == []

    # 达到上限：跳过毒消息、提示用户、处理后续正常消息并推进游标。
    assert await poller.poll_once() == "ok"
    assert store.wechat()["get_updates_buf"] == "cursor-3"
    assert [call["text"] for call in assistant.calls] == ["正常消息"]
    texts = [item["text"] for item in client.sent]
    assert any("已跳过" in text for text in texts)
    assert "好的，收到。" in texts
    assert poller.retry_delay == 2.0
    assert "poison-1" not in poller._failures


async def test_wechat_poller_uses_seq_and_create_time_when_ids_missing(
    tmp_path: Path,
) -> None:
    store = ImConnectorStore(tmp_path / "im.json")
    _seed_wechat(store)
    message = _wechat_message(context_token="ctx-1")
    message.pop("message_id")
    message["seq"] = 7
    message["create_time_ms"] = 1700000000000
    client = FakeWechatClient(updates=[{"ret": 0, "get_updates_buf": "c2", "msgs": [message]}])
    assistant = FakeAssistant()
    poller = WechatPoller(client=client, store=store, assistant=assistant)  # type: ignore[arg-type]
    assert await poller.poll_once() == "ok"
    assert assistant.calls[0]["message_id"] == "7-1700000000000"


async def test_wechat_flush_pending_removes_only_sent_notices(tmp_path: Path) -> None:
    store = ImConnectorStore(tmp_path / "im.json")
    _seed_wechat(store)
    for text in ("notice-1", "notice-2", "notice-3"):
        store.add_pending_notice(text)

    class FlakyClient(FakeWechatClient):
        def __init__(self) -> None:
            super().__init__()
            self.fail_texts: set[str] = {"notice-2"}

        async def send_text(self, *, token, to_user_id, text, context_token, base_url=None):  # noqa: ANN001
            if text in self.fail_texts:
                raise WechatApiError("发送失败")
            return await super().send_text(
                token=token,
                to_user_id=to_user_id,
                text=text,
                context_token=context_token,
                base_url=base_url,
            )

    client = FlakyClient()
    poller = WechatPoller(client=client, store=store, assistant=FakeAssistant())  # type: ignore[arg-type]
    await poller._flush_pending("wxid_owner", "ctx-1", "fake-bot-token")

    # 成功发出的 notice-1 已从落盘移除；失败的 notice-2 与未发的 notice-3 保留。
    assert [item["text"] for item in client.sent] == ["notice-1"]
    assert store.pending_notices() == ["notice-2", "notice-3"]

    client.fail_texts.clear()
    await poller._flush_pending("wxid_owner", "ctx-1", "fake-bot-token")
    assert store.pending_notices() == []
    assert [item["text"] for item in client.sent] == ["notice-1", "notice-2", "notice-3"]


async def test_wechat_notify_expired_stops_poller(container: Container) -> None:
    store = container.im_connectors.store
    _seed_wechat(store)
    store.update_wechat(last_context_token="ctx-1")

    class ExpiredClient(FakeWechatClient):
        async def send_text(self, **kwargs):  # noqa: ANN003
            raise WechatSessionExpired("-14")

    client = ExpiredClient()
    poller = WechatPoller(
        client=client,  # type: ignore[arg-type]
        store=store,
        assistant=container.im_connectors.wechat.assistant,
    )
    poller.running = True
    poller.connected = True
    service = WechatImService(
        enabled=True,
        api_base="https://ilink.example",
        assistant=container.im_connectors.wechat.assistant,
        store=store,
        client=client,  # type: ignore[arg-type]
        poller=poller,
    )
    assert await service.notify("任务已完成：示例") is False
    assert store.wechat()["needs_reauth"] is True
    assert poller.running is False
    assert poller.connected is False


async def test_wechat_notify_plain_failure_keeps_poller(container: Container) -> None:
    store = container.im_connectors.store
    _seed_wechat(store)
    store.update_wechat(last_context_token="ctx-1")

    class FailingClient(FakeWechatClient):
        async def send_text(self, **kwargs):  # noqa: ANN003
            raise WechatApiError("网络抖动")

    client = FailingClient()
    poller = WechatPoller(
        client=client,  # type: ignore[arg-type]
        store=store,
        assistant=container.im_connectors.wechat.assistant,
    )
    poller.running = True
    poller.connected = True
    service = WechatImService(
        enabled=True,
        api_base="https://ilink.example",
        assistant=container.im_connectors.wechat.assistant,
        store=store,
        client=client,  # type: ignore[arg-type]
        poller=poller,
    )
    assert await service.notify("任务已完成：示例") is False
    assert store.wechat()["needs_reauth"] is not True
    assert store.pending_notices() == ["任务已完成：示例"]
    # 普通发送失败只排队，不停 poller。
    assert poller.running is True


async def test_wechat_poller_marks_reauth_on_minus_14(container: Container) -> None:
    store = container.im_connectors.store
    _seed_wechat(store)
    client = FakeWechatClient()
    client.get_updates = _raise_expired  # type: ignore[method-assign]
    service = WechatImService(
        enabled=True,
        api_base="https://ilink.example",
        assistant=container.im_connectors.wechat.assistant,
        store=store,
        client=client,  # type: ignore[arg-type]
        poller=WechatPoller(
            client=client,  # type: ignore[arg-type]
            store=store,
            assistant=container.im_connectors.wechat.assistant,
        ),
    )
    assert await service.poller.poll_once() == "reauth"
    status = service.status()
    assert status["needs_reauth"] is True
    assert status["connected"] is False
    assert "重新扫码" in status["message"]


async def _raise_expired(*args, **kwargs):  # noqa: ANN002, ANN003
    raise WechatSessionExpired("-14")


async def test_wechat_restart_resumes_persisted_cursor(tmp_path: Path) -> None:
    store = ImConnectorStore(tmp_path / "im.json")
    _seed_wechat(store)
    store.update_wechat(get_updates_buf="cursor-from-disk")
    client = FakeWechatClient(updates=[{"ret": 0, "msgs": [], "get_updates_buf": "next"}])
    poller = WechatPoller(
        client=client,  # type: ignore[arg-type]
        store=store,
        assistant=FakeAssistant(),
    )
    await poller._run()
    # 第一轮用磁盘游标；第二轮 fake 抛 -14 结束循环，不会回到空游标。
    assert client.cursors[0] == "cursor-from-disk"
    assert store.wechat()["get_updates_buf"] == "next"


async def test_wechat_notification_queues_and_flushes(container: Container) -> None:
    store = container.im_connectors.store
    _seed_wechat(store)
    client = FakeWechatClient(
        updates=[
            {
                "ret": 0,
                "get_updates_buf": "cursor-2",
                "msgs": [_wechat_message(context_token="ctx-live")],
            }
        ]
    )
    service = WechatImService(
        enabled=True,
        api_base="https://ilink.example",
        assistant=container.im_connectors.wechat.assistant,
        store=store,
        client=client,  # type: ignore[arg-type]
        poller=WechatPoller(
            client=client,  # type: ignore[arg-type]
            store=store,
            assistant=container.im_connectors.wechat.assistant,
        ),
    )
    # 互动窗口外 / 还没有 context_token：入队，不假装推送成功。
    assert await service.notify("任务已完成：示例") is False
    assert store.wechat()["pending_notices"] == ["任务已完成：示例"]

    await service.poller.poll_once()
    texts = [item["text"] for item in client.sent]
    assert "[local-echo]" in texts[0]
    assert "任务已完成：示例" in texts
    assert store.wechat()["pending_notices"] == []


# ---------------------------------------------------------------- API / 安全


def test_im_api_never_returns_wechat_token(
    settings: Settings, db_schema: None, tmp_path: Path
) -> None:
    secret = "fake-bot-token-must-not-leak"
    store = ImConnectorStore(settings.im_connectors_path)
    store.update_wechat(
        bot_token=secret,
        ilink_bot_id="fake-bot-id",
        baseurl="https://ilink.example",
        ilink_user_id="wxid_owner",
        last_context_token="fake-context-token",
    )
    configured = settings.model_copy(update={"wechat_im_enabled": False})
    app = create_app(configured)
    with TestClient(app) as client:
        status = client.get("/api/v1/im-connectors")
        assert status.status_code == 200
        body = status.text
        assert secret not in body
        assert "fake-context-token" not in body
        listing = client.get("/api/v1/mcp-connectors")
        assert listing.status_code == 200
        assert secret not in listing.text
        ids = {item["id"] for item in listing.json()["data"]["items"]}
        assert {"feishu", "wechat"} <= ids

    # POSIX 用 st_mode；Windows 的 stat 不反映 chmod（实测 0666），改为校验
    # 平台原语 secure_file（icacls）确实收权成功，而不是删掉权限断言。
    if platforms.IS_WINDOWS:
        assert platforms.secure_file(settings.im_connectors_path) is True
    else:
        assert stat.S_IMODE(os.stat(settings.im_connectors_path).st_mode) == 0o600


@pytest.mark.skipif(platforms.IS_WINDOWS, reason="POSIX 目录权限位")
def test_im_store_tightens_existing_parent_directory(tmp_path: Path) -> None:
    parent = tmp_path / "im-state"
    parent.mkdir()
    os.chmod(parent, 0o755)
    store = ImConnectorStore(parent / "im.json")
    store.save({"feishu": {"chat_id": "oc_chat_1"}})
    assert stat.S_IMODE(os.stat(parent).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(parent / "im.json").st_mode) == 0o600


def test_im_api_hides_internal_im_errors(settings: Settings, db_schema: None) -> None:
    store = ImConnectorStore(settings.im_connectors_path)
    store.update_wechat(
        bot_token="fake-bot-token",
        ilink_bot_id="fake-bot-id",
        baseurl="https://ilink.example",
        ilink_user_id="wxid_owner",
        last_error="WechatApiError: ret/errcode=500",
    )
    configured = settings.model_copy(update={"wechat_im_enabled": False})
    app = create_app(configured)
    with TestClient(app) as client:
        response = client.get("/api/v1/im-connectors")
        assert response.status_code == 200
        body = response.text
        assert "微信连接异常，正在自动重试" in body
        assert "WechatApiError" not in body
        assert "errcode" not in body
        assert "Traceback" not in body


def test_im_api_connect_feishu_without_config_explains(settings: Settings, db_schema: None) -> None:
    app = create_app(settings)
    with TestClient(app) as client:
        response = client.post("/api/v1/im-connectors/feishu/connect")
        assert response.status_code == 422
        assert "FLUX_FEISHU_IM_APP_ID" in response.json()["message"]


# ---------------------------------------------------------------- 任务通知


async def test_task_terminal_event_pushes_to_connected_im(
    container: Container,
) -> None:
    service = container.im_connectors
    feishu_client = FakeFeishuClient()
    wechat_client = FakeWechatClient()
    service.feishu.client = feishu_client  # type: ignore[assignment]
    service.wechat.client = wechat_client  # type: ignore[assignment]
    service.store.update_feishu(chat_id="oc_chat_1")
    _seed_wechat(service.store)
    service.store.update_wechat(last_context_token="ctx-1")

    task = await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="修复登录缺陷",
        priority=100,
        project_id=None,
        agent_id=None,
    )
    bus = EventBus()
    service.attach(bus)
    await bus.publish(
        Events.TASK_COMPLETED,
        {"task_id": str(task.id), "status": "completed", "description": task.description},
    )
    # 通知在后台任务里发送，不阻塞任务收尾。
    for _ in range(50):
        if feishu_client.sent and wechat_client.sent:
            break
        await asyncio.sleep(0.01)
    assert feishu_client.sent and feishu_client.sent[0][0] == "oc_chat_1"
    assert "任务已完成" in feishu_client.sent[0][1]
    assert wechat_client.sent and "任务已完成" in wechat_client.sent[0]["text"]
    assert wechat_client.sent[0]["context_token"] == "ctx-1"


async def test_wechat_ilink_client_headers_and_defaults(tmp_path: Path) -> None:
    """协议客户端不把 Authorization 加到二维码状态查询上，也不编造 context_token。"""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"qrcode": "q", "qrcode_img_content": "https://x"})

    client = WechatIlinkClient(
        api_base="https://ilink.example",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    await client.get_bot_qrcode()
    assert seen[0].headers["iLink-App-Id"] == "bot"
    assert seen[0].headers["AuthorizationType"] == "ilink_bot_token"
    assert "Authorization" not in seen[0].headers

    with pytest.raises(WechatApiError):
        await client.send_text(
            token="fake",
            to_user_id="wxid_owner",
            text="hi",
            context_token="",
        )
    await client.aclose()
