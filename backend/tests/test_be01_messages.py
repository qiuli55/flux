"""BE-01 发送消息扩展：幂等、正文上限、技能 / 连接器、target 语义。

覆盖验收口径：
- AC-API-050（client_message_id 相同内容幂等 / 不同内容 409）；
- AC-API-055（消息与 user_message 事件带 client_message_id，且走打码投影）；
- AC-TH-024（幂等发送）、AC-TH-005（target=agent）；
- AC-IN-010 / AC-IN-011 的服务端部分（正文上限 ≥ 10,000 字）。
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from deepseek_harness import Notification, RunResult
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime.dsh_client import FluxDshClient
from flux.main import create_app
from tests.fakes import (
    DshBehavior,
    FakeDshHarness,
    FakeDshHarnessFactory,
    default_dsh_behavior,
)

PREFIX = "/api/v1"


@pytest.fixture(autouse=True)
def _schema(db_schema: None) -> None:
    """本模块自建 app 实例（fake DSH），显式声明建表依赖。"""


def _create(client: TestClient, description: str = "普通对话", **extra: Any) -> dict:
    response = client.post(f"{PREFIX}/tasks", json={"description": description, **extra})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _messages(client: TestClient, task_id: str) -> list[dict]:
    response = client.get(f"{PREFIX}/tasks/{task_id}/messages", params={"limit": 200})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _events(client: TestClient, task_id: str) -> list[dict]:
    response = client.get(f"{PREFIX}/tasks/{task_id}/events", params={"after_seq": 0})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _hold_behavior(
    harness: FakeDshHarness,
    instruction: str,
    session_id: str | None,
    on_notification: Callable[[Notification], None] | None,
) -> RunResult:
    """替身行为：Run 一直不结束，模拟「执行中的 Agent」。"""
    harness.cancel_event.wait(timeout=10)
    return RunResult(
        session_id=session_id or "session",
        final_response="",
        finish_reason="cancelled",
        events=[],
        notifications=[],
    )


@contextmanager
def _solo(
    settings: Settings, tmp_path: Path, *, behavior: DshBehavior = default_dsh_behavior
) -> Iterator[tuple[TestClient, FakeDshHarnessFactory]]:
    """带 fake DSH 的 app：target=agent 起的是替身 Run，不碰真实 runtime。"""
    root = tmp_path / "project"
    root.mkdir(exist_ok=True)
    enabled = settings.model_copy(
        update={
            "dsh_enabled": True,
            "dsh_home": str(tmp_path / "dsh-home"),
            "dsh_workspace": str(tmp_path / "dsh-ws"),
            "workspace_root": str(root),
        }
    )
    app = create_app(enabled)
    factory = FakeDshHarnessFactory(behavior)
    with TestClient(app) as client:
        container = app.state.container
        container.dsh = FluxDshClient(
            enabled,
            bus=container.bus,
            harness_factory=factory,
            token_service=container.agent_tokens,
        )
        try:
            yield client, factory
        finally:
            for harness in factory.created:
                harness.cancel_event.set()


def _wait_harnesses(factory: FakeDshHarnessFactory, count: int, *, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while len(factory.created) < count and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(factory.created) == count


def _wait_assistant_reply(client: TestClient, task_id: str, *, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        messages = _messages(client, task_id)
        assistants = [item for item in messages if item["role"] == "assistant"]
        if assistants:
            return assistants[-1]
        last = messages[-1] if messages else {}
        time.sleep(0.01)
    raise AssertionError(f"未在 {timeout}s 内看到助手回复，最后一条 {last.get('seq')}")


def _wait_event(client: TestClient, task_id: str, event_type: str, *, timeout: float = 5.0) -> dict:
    """消息落库与事件发布是两个步骤，断言事件前显式等它出现。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events = [item for item in _events(client, task_id) if item["type"] == event_type]
        if events:
            return events[-1]
        time.sleep(0.01)
    raise AssertionError(f"未在 {timeout}s 内看到 {event_type} 事件")


def _wait_terminal(client: TestClient, task_id: str, *, timeout: float = 5.0) -> None:
    """等 fake Run 收尾，避免 app 关闭后后台线程仍写库。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = client.get(f"{PREFIX}/tasks/{task_id}").json()["data"]["status"]
        if status in {"completed", "failed", "cancelled"}:
            return
        time.sleep(0.01)


# --- client_message_id 幂等 ---


def test_client_message_id_is_idempotent(client: TestClient) -> None:
    task = _create(client)
    client_message_id = str(uuid.uuid4())
    body = {"content": "同一句话", "client_message_id": client_message_id}

    first = client.post(f"{PREFIX}/tasks/{task['id']}/messages", json=body)
    assert first.status_code == 200, first.text
    second = client.post(f"{PREFIX}/tasks/{task['id']}/messages", json=body)
    assert second.status_code == 200, second.text
    assert second.json()["data"]["messages"][0]["id"] == first.json()["data"]["messages"][0]["id"]

    messages = _messages(client, task["id"])
    with_id = [item for item in messages if item["client_message_id"] == client_message_id]
    assert len(with_id) == 1
    assert with_id[0]["id"] == first.json()["data"]["messages"][0]["id"]

    conflict = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "换了内容", "client_message_id": client_message_id},
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "operation_conflict"


def test_user_message_event_carries_client_message_id(client: TestClient) -> None:
    task = _create(client)
    client_message_id = str(uuid.uuid4())
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "带幂等键", "client_message_id": client_message_id},
    )
    assert response.status_code == 200
    user_message = response.json()["data"]["messages"][0]
    assert user_message["client_message_id"] == client_message_id

    events = [item for item in _events(client, task["id"]) if item["type"] == "user_message"]
    assert events
    assert events[-1]["data"]["message"]["client_message_id"] == client_message_id


def test_client_message_id_null_for_old_messages(client: TestClient) -> None:
    task = _create(client)
    client.post(f"{PREFIX}/tasks/{task['id']}/messages", json={"content": "旧客户端"})
    messages = _messages(client, task["id"])
    assert messages[0]["client_message_id"] is None


# --- 正文上限 ---


def test_content_limit_is_10000(client: TestClient) -> None:
    task = _create(client, "大文本")
    ok_10k = client.post(f"{PREFIX}/tasks/{task['id']}/messages", json={"content": "字" * 10000})
    assert ok_10k.status_code == 200, ok_10k.text

    too_long = client.post(f"{PREFIX}/tasks/{task['id']}/messages", json={"content": "字" * 10001})
    assert too_long.status_code == 422

    task_two = _create(client, "旧上限")
    old_limit = client.post(
        f"{PREFIX}/tasks/{task_two['id']}/messages", json={"content": "字" * 8000}
    )
    assert old_limit.status_code == 200, old_limit.text


# --- skill / connectors ---


def test_skill_and_connectors_are_accepted_and_stored(client: TestClient) -> None:
    task = _create(client)
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={
            "content": "用技能查一下",
            "skill": "auto",
            "connectors": ["auto", "mcp-calendar"],
        },
    )
    assert response.status_code == 200, response.text
    payload = response.json()["data"]["messages"][0]["payload"]
    assert payload["skill"] == "auto"
    assert payload["connectors"] == ["auto", "mcp-calendar"]


def test_invalid_skill_or_connectors_are_422(client: TestClient) -> None:
    task = _create(client)
    bad_skill = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "x", "skill": "bad skill!"},
    )
    assert bad_skill.status_code == 422
    bad_connector = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "x", "connectors": ["bad id!"]},
    )
    assert bad_connector.status_code == 422


# --- target 语义 ---


def test_no_target_keeps_synchronous_200(client: TestClient) -> None:
    task = _create(client)
    response = client.post(f"{PREFIX}/tasks/{task['id']}/messages", json={"content": "你好"})
    assert response.status_code == 200
    messages = response.json()["data"]["messages"]
    assert [item["role"] for item in messages] == ["user", "assistant"]
    assert messages[1]["content"]


def test_target_assistant_returns_202_and_replies_via_events(client: TestClient) -> None:
    task = _create(client)
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "助手在吗", "target": "assistant"},
    )
    assert response.status_code == 202, response.text
    data = response.json()["data"]
    assert data["message"]["role"] == "user"
    assert data["queued"] is True

    reply = _wait_assistant_reply(client, task["id"])
    assert "助手在吗" in reply["content"]
    event = _wait_event(client, task["id"], "assistant_message")
    assert event["data"]["message"]["id"] == reply["id"]


def test_target_agent_starts_new_run_when_idle(settings: Settings, tmp_path: Path) -> None:
    with _solo(settings, tmp_path) as (client, factory):
        task = _create(client, "交给执行 Agent", start=False)
        response = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "开始执行", "target": "agent"},
        )
        assert response.status_code == 202, response.text
        data = response.json()["data"]
        assert data["message"]["role"] == "user"
        assert data["queued"] is False
        _wait_harnesses(factory, 1)
        # 用户消息落库且任务进入执行中
        assert _messages(client, task["id"])[0]["content"] == "开始执行"
        assert client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["status"] in {
            "running",
            "completed",
        }
        _wait_terminal(client, task["id"])


def test_target_agent_queues_while_running(settings: Settings, tmp_path: Path) -> None:
    with _solo(settings, tmp_path, behavior=_hold_behavior) as (client, factory):
        task = _create(client, "运行中排队", start=False)
        first = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "第一句", "target": "agent"},
        )
        assert first.status_code == 202
        assert first.json()["data"]["queued"] is False
        _wait_harnesses(factory, 1)

        second = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "运行中再说一句", "target": "agent"},
        )
        assert second.status_code == 202, second.text
        assert second.json()["data"]["queued"] is True
        # 不打断当前轮：没有起第二个 Run
        time.sleep(0.1)
        assert len(factory.created) == 1
        assert [item["content"] for item in _messages(client, task["id"])] == [
            "第一句",
            "运行中再说一句",
        ]
        # 放行替身 Run 并等收尾，避免 app 关闭后后台线程仍写库。
        # BE-01 裁定 4：本轮结束后排队消息会自动交付并起下一轮；替身同样一直不结束，
        # 因此要把第二个 Run 也放行，任务才会真正落终态。
        factory.created[0].cancel_event.set()
        _wait_harnesses(factory, 2)
        factory.created[1].cancel_event.set()
        _wait_terminal(client, task["id"])


def test_target_agent_reopens_finished_conversation(settings: Settings, tmp_path: Path) -> None:
    with _solo(settings, tmp_path) as (client, factory):
        task = _create(client, "终态续跑", start=False)
        assert client.post(f"{PREFIX}/tasks/{task['id']}/cancel").status_code == 200

        response = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "继续做", "target": "agent"},
        )
        assert response.status_code == 202, response.text
        _wait_harnesses(factory, 1)
        assert client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["status"] in {
            "running",
            "completed",
        }
        _wait_terminal(client, task["id"])


def test_message_execution_selection_is_applied(client: TestClient) -> None:
    task = _create(client, "执行设置")
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "把思考关掉", "execution": {"thinking": "none"}},
    )
    assert response.status_code == 200, response.text
    updated = client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]
    assert updated["execution"]["thinking"] == "none"


# --- 错误响应脱敏 ---

#: 两种典型密钥形态：带前缀的 API Key 与无前缀 JWT。
_SK_KEY = "sk-ant-api03-" + "A1b2C3d4E5f6G7h8" * 4
_JWT = (
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
)


def _assert_not_echoed(response: Any, *secrets: str) -> None:
    for secret in secrets:
        assert secret not in response.text


def test_too_long_message_does_not_echo_content(client: TestClient) -> None:
    """超过 10000 字的 422 不得把整段正文（可能含密钥 / token）原样回传。"""
    task = _create(client, "超长正文脱敏")
    content = f"{_SK_KEY}\n{_JWT}\n" + "字" * 10001
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": content},
    )

    assert response.status_code == 422
    _assert_not_echoed(response, _SK_KEY, _JWT)
    details = response.json()["data"]
    assert any(item.get("loc", [])[-1:] == ["content"] for item in details)
    assert all("input" not in item for item in details)
    # 仍保留客户端需要的定位 / 类型 / 文案。
    assert all({"loc", "type", "msg"} <= set(item) for item in details)


def test_secure_input_validation_error_does_not_echo_value(client: TestClient) -> None:
    """安全输入 value 超长时，422 也不得回显用户填的密钥。"""
    task = _create(client, "安全输入脱敏")
    secret = _SK_KEY + "x" * 5000  # 超过 value 的 4096 上限
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/secure-input",
        json={"message_id": str(uuid.uuid4()), "value": secret},
    )

    assert response.status_code == 422
    _assert_not_echoed(response, secret, _SK_KEY)
    details = response.json()["data"]
    assert any(item.get("loc", [])[-1:] == ["value"] for item in details)
    assert all("input" not in item for item in details)


def test_api_key_validation_error_does_not_echo_key(client: TestClient) -> None:
    """密钥库 api_key 超长时同样只回 loc / type / msg，不回显明文。"""
    secret = _SK_KEY + "x" * 5000
    response = client.post(
        f"{PREFIX}/keys",
        json={
            "name": "脱敏用例",
            "provider": "anthropic",
            "api_key": secret,
        },
    )

    assert response.status_code == 422
    _assert_not_echoed(response, secret, _SK_KEY)


def test_domain_conflict_does_not_echo_message_content(client: TestClient) -> None:
    """幂等冲突的 409 只带 client_message_id，不回传消息正文（可能含密钥）。"""
    task = _create(client, "冲突脱敏")
    client_message_id = str(uuid.uuid4())
    first = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "第一条", "client_message_id": client_message_id},
    )
    assert first.status_code == 200, first.text

    secret_content = f"换了内容 {_SK_KEY} {_JWT}"
    conflict = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": secret_content, "client_message_id": client_message_id},
    )
    assert conflict.status_code == 409
    _assert_not_echoed(conflict, _SK_KEY, _JWT, secret_content)
    assert conflict.json()["data"]["client_message_id"] == client_message_id
