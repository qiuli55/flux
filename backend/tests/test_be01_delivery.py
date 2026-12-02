"""BE-01 裁定 4：target=agent 排队消息持久化与「继续发送」。

覆盖：
- 运行中排队消息落库为 queued，同一进程内本轮结束后自动交付并置 delivered；
- 「重启」（同一数据库新 app）后 queued 批量变 pending_send，不自动开新一轮；
- ``POST /tasks/{id}/messages/{mid}/deliver`` 在空闲 / 终态开新轮，运行中重新排队；
- 只有 pending_send 可交付（连点 / 普通消息 409，他人消息 / 不存在 404）；
- 重启后交付使用原消息的正文、附件、execution / skill / connectors。
"""

from __future__ import annotations

import json
import sqlite3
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


def _create(client: TestClient, description: str = "交付测试", **extra: Any) -> dict:
    response = client.post(
        f"{PREFIX}/tasks", json={"description": description, "start": False, **extra}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _messages(client: TestClient, task_id: str) -> list[dict]:
    response = client.get(f"{PREFIX}/tasks/{task_id}/messages", params={"limit": 200})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _message_by_content(client: TestClient, task_id: str, content: str) -> dict:
    for item in _messages(client, task_id):
        if item["content"] == content:
            return item
    raise AssertionError(f"没有找到消息 {content!r}")


def _wait_until(predicate: Callable[[], bool], *, timeout: float = 5.0, label: str = "") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(f"超时未满足：{label}")


def _wait_harnesses(factory: FakeDshHarnessFactory, count: int, *, timeout: float = 5.0) -> None:
    _wait_until(
        lambda: len(factory.created) >= count,
        timeout=timeout,
        label=f"harness 数量达到 {count}",
    )


def _hold_behavior(
    harness: FakeDshHarness,
    instruction: str,
    session_id: str | None,
    on_notification: Callable[[Notification], None] | None,
) -> RunResult:
    harness.cancel_event.wait(timeout=10)
    return RunResult(
        session_id=session_id or "session",
        final_response="",
        finish_reason="cancelled",
        events=[],
        notifications=[],
    )


@contextmanager
def _app(
    settings: Settings,
    tmp_path: Path,
    *,
    behavior: DshBehavior = default_dsh_behavior,
    suffix: str = "",
    startup_recovery: bool = True,
) -> Iterator[tuple[TestClient, FakeDshHarnessFactory, Settings]]:
    """带 fake DSH 的 app；suffix 用于同一数据库上模拟另一个进程。

    ``startup_recovery=False`` 用于「新进程」：跳过 DSH 孤儿 Run 对账，
    否则同一测试进程里旧 app 的 fake Run（没有真实 pid）会被误判为遗留 Run。
    真实部署里对账应有活进程 / 宽限期保护；这里只需验证 queued → pending_send。
    """
    root = tmp_path / f"project{suffix}"
    root.mkdir(exist_ok=True)
    enabled = settings.model_copy(
        update={
            "dsh_enabled": True,
            "dsh_home": str(tmp_path / f"dsh-home{suffix}"),
            "dsh_workspace": str(tmp_path / f"dsh-ws{suffix}"),
            "workspace_root": str(root),
        }
    )
    app_settings = (
        enabled if startup_recovery else enabled.model_copy(update={"dsh_enabled": False})
    )
    app = create_app(app_settings)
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
            yield client, factory, enabled
        finally:
            for harness in factory.created:
                harness.cancel_event.set()


def _db_path(settings: Settings) -> str:
    return settings.database_url.split("///", 1)[1]


def _set_status_in_db(settings: Settings, message_id: str, status: str) -> None:
    """模拟「上一进程留下的 pending_send」：直接改库，避开跨事件循环调用仓储。"""
    with sqlite3.connect(_db_path(settings)) as connection:
        cursor = connection.execute(
            "UPDATE task_messages SET delivery_status = ? WHERE id = ?",
            (status, uuid.UUID(message_id).hex),
        )
        assert cursor.rowcount == 1
        connection.commit()


def _insert_pending_message(
    settings: Settings,
    task_id: str,
    content: str,
    payload: dict[str, Any] | None = None,
) -> str:
    """直接落一条 pending_send 消息（模拟上一进程留下的待发送消息）。

    不走 ``POST /messages``：那会触发平台助手回复并把任务推进 running，
    掩盖「任务其实是空闲的，/deliver 应当开新轮」这一被测语义。
    """
    message_id = uuid.uuid4()
    task_hex = uuid.UUID(task_id).hex
    with sqlite3.connect(_db_path(settings)) as connection:
        seq = connection.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM task_messages WHERE task_id = ?",
            (task_hex,),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO task_messages "
            "(id, task_id, seq, role, kind, content, payload, created_at, updated_at, "
            "delivery_status) VALUES (?, ?, ?, 'user', 'text', ?, ?, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'pending_send')",
            (
                message_id.hex,
                task_hex,
                seq,
                content,
                json.dumps(payload, ensure_ascii=False) if payload else None,
            ),
        )
        connection.commit()
    return str(message_id)


def _wait_prompts(factory: FakeDshHarnessFactory, index: int, *, timeout: float = 5.0) -> None:
    """harness 创建与 run() 执行不在同一拍：断言指令前先等它真的跑起来。"""
    _wait_until(
        lambda: len(factory.created) > index and bool(factory.created[index].prompts),
        timeout=timeout,
        label=f"第 {index + 1} 个 harness 收到指令",
    )


def _status_in_db(settings: Settings, message_id: str) -> str | None:
    with sqlite3.connect(_db_path(settings)) as connection:
        row = connection.execute(
            "SELECT delivery_status FROM task_messages WHERE id = ?",
            (uuid.UUID(message_id).hex,),
        ).fetchone()
    assert row is not None
    return row[0]


# --- 同进程：运行中排队 → 本轮结束自动交付 ---


def test_running_message_is_queued_then_delivered_automatically(
    settings: Settings, tmp_path: Path
) -> None:
    instructions: list[str] = []

    def behavior(
        harness: FakeDshHarness,
        instruction: str,
        session_id: str | None,
        on_notification: Callable[[Notification], None] | None,
    ) -> RunResult:
        instructions.append(instruction)
        if len(instructions) == 1:
            return _hold_behavior(harness, instruction, session_id, on_notification)
        return default_dsh_behavior(harness, instruction, session_id, on_notification)

    with _app(settings, tmp_path, behavior=behavior) as (client, factory, enabled):
        task = _create(client, "同进程自动交付")
        first = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "第一句", "target": "agent"},
        )
        assert first.status_code == 202, first.text
        assert first.json()["data"]["message"]["delivery_status"] == "delivered"
        _wait_harnesses(factory, 1)

        second = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "运行中排队", "target": "agent"},
        )
        assert second.status_code == 202, second.text
        assert second.json()["data"]["queued"] is True
        assert second.json()["data"]["message"]["delivery_status"] == "queued"
        # 消息本体已经落库（不是只存在内存里）。
        assert _message_by_content(client, task["id"], "运行中排队")["delivery_status"] == "queued"
        assert _status_in_db(enabled, second.json()["data"]["message"]["id"]) == "queued"
        time.sleep(0.1)
        assert len(factory.created) == 1  # 不打断当前轮

        # 放行第一轮 → 收尾钩子自动交付排队消息，起第二轮。
        factory.created[0].cancel_event.set()
        _wait_harnesses(factory, 2)
        _wait_until(
            lambda: (
                _message_by_content(client, task["id"], "运行中排队")["delivery_status"]
                == "delivered"
            ),
            label="排队消息自动交付后置 delivered",
        )
        _wait_until(
            lambda: len(instructions) >= 2,
            label="自动交付后的第二轮真的收到指令",
        )
        assert "运行中排队" in instructions[-1]


# --- 重启：queued → pending_send，不自动续发 ---


def test_restart_marks_queued_pending_without_starting_a_run(
    settings: Settings, tmp_path: Path
) -> None:
    with _app(settings, tmp_path, behavior=_hold_behavior, suffix="-old") as (
        old_client,
        old_factory,
        enabled,
    ):
        task = _create(old_client, "重启不续发")
        first = old_client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "第一轮", "target": "agent"},
        )
        assert first.status_code == 202, first.text
        _wait_harnesses(old_factory, 1)

        queued = old_client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "重启后等我点", "target": "agent"},
        )
        assert queued.status_code == 202, queued.text
        queued_id = queued.json()["data"]["message"]["id"]
        status_before = old_client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["status"]

        # 「重启」：同一数据库、新 app / 容器（旧进程还没真正退出，模拟崩溃现场）。
        with _app(
            enabled,
            tmp_path,
            behavior=_hold_behavior,
            suffix="-new",
            startup_recovery=False,
        ) as (new_client, new_factory, _):
            _wait_until(
                lambda: _status_in_db(enabled, queued_id) == "pending_send",
                label="启动时 queued 变为 pending_send",
            )
            messages = _messages(new_client, task["id"])
            assert (
                _message_by_content(new_client, task["id"], "重启后等我点")["delivery_status"]
                == "pending_send"
            )
            assert [item["content"] for item in messages][-1] == "重启后等我点"
            # 没有自动开新一轮，任务状态不变。
            time.sleep(0.2)
            assert new_factory.created == []
            assert (
                new_client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["status"]
                == status_before
            )

            # 收掉旧进程的 Run，确认收尾钩子也不会把 pending_send 续发。
            old_factory.created[0].cancel_event.set()
            _wait_until(
                lambda: (
                    new_client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["status"]
                    in {"completed", "failed", "cancelled"}
                ),
                label="旧 Run 收尾",
            )
            time.sleep(0.1)
            assert new_factory.created == []


# --- /deliver 语义 ---


def test_deliver_starts_new_run_and_is_idempotent_guard(settings: Settings, tmp_path: Path) -> None:
    with _app(settings, tmp_path) as (client, factory, enabled):
        task = _create(client, "继续发送")
        version_before = task["state_version"]
        message_id = _insert_pending_message(enabled, task["id"], "待发送")

        delivered = client.post(f"{PREFIX}/tasks/{task['id']}/messages/{message_id}/deliver")
        assert delivered.status_code == 202, delivered.text
        body = delivered.json()["data"]
        assert body["queued"] is False
        assert body["message"]["delivery_status"] == "delivered"
        # 返回任务投影；开新轮后 state_version 照常递增，并推送 task_state。
        assert body["task"]["id"] == task["id"]
        assert body["task"]["state_version"] > version_before
        events = client.get(f"{PREFIX}/tasks/{task['id']}/events", params={"after_seq": 0}).json()[
            "data"
        ]
        assert any(item["type"] == "task_state" for item in events)
        _wait_prompts(factory, 0)
        assert "待发送" in factory.created[0].prompts[0]

        # 再点一次：已经不是 pending_send。
        again = client.post(f"{PREFIX}/tasks/{task['id']}/messages/{message_id}/deliver")
        assert again.status_code == 409
        assert again.json()["code"] == "message_not_pending"
        assert again.json()["message"]


def test_deliver_requeues_while_running(settings: Settings, tmp_path: Path) -> None:
    with _app(settings, tmp_path, behavior=_hold_behavior) as (client, factory, enabled):
        task = _create(client, "运行中继续发送")
        first = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "第一轮", "target": "agent"},
        )
        assert first.status_code == 202
        _wait_harnesses(factory, 1)

        sent = client.post(f"{PREFIX}/tasks/{task['id']}/messages", json={"content": "稍后发送"})
        message_id = sent.json()["data"]["messages"][0]["id"]
        _set_status_in_db(enabled, message_id, "pending_send")

        response = client.post(f"{PREFIX}/tasks/{task['id']}/messages/{message_id}/deliver")
        assert response.status_code == 202, response.text
        assert response.json()["data"]["queued"] is True
        assert response.json()["data"]["message"]["delivery_status"] == "queued"
        time.sleep(0.1)
        assert len(factory.created) == 1  # 运行中只重新排队
        factory.created[0].cancel_event.set()


def test_deliver_message_lookup_errors(settings: Settings, tmp_path: Path) -> None:
    with _app(settings, tmp_path) as (client, _, enabled):
        task = _create(client, "错误路径")
        other = _create(client, "别人的对话")

        # 普通消息（delivery_status = NULL）→ 409
        sent = client.post(f"{PREFIX}/tasks/{task['id']}/messages", json={"content": "普通"})
        message_id = sent.json()["data"]["messages"][0]["id"]
        normal = client.post(f"{PREFIX}/tasks/{task['id']}/messages/{message_id}/deliver")
        assert normal.status_code == 409
        assert normal.json()["code"] == "message_not_pending"

        # 他人任务的消息 id → 404
        _set_status_in_db(enabled, message_id, "pending_send")
        wrong_task = client.post(f"{PREFIX}/tasks/{other['id']}/messages/{message_id}/deliver")
        assert wrong_task.status_code == 404

        # 不存在的消息 id → 404
        missing = client.post(f"{PREFIX}/tasks/{task['id']}/messages/{uuid.uuid4()}/deliver")
        assert missing.status_code == 404

        # 非法消息 id → 404（不是 422）
        invalid = client.post(f"{PREFIX}/tasks/{task['id']}/messages/not-a-uuid/deliver")
        assert invalid.status_code == 404


def test_deliver_terminal_task_reopens(settings: Settings, tmp_path: Path) -> None:
    with _app(settings, tmp_path) as (client, factory, enabled):
        task = _create(client, "终态继续发送")
        assert client.post(f"{PREFIX}/tasks/{task['id']}/cancel").status_code == 200
        message_id = _insert_pending_message(enabled, task["id"], "再跑一次")

        response = client.post(f"{PREFIX}/tasks/{task['id']}/messages/{message_id}/deliver")
        assert response.status_code == 202, response.text
        body = response.json()["data"]
        assert body["queued"] is False
        assert body["message"]["delivery_status"] == "delivered"
        assert body["task"]["id"] == task["id"]
        _wait_prompts(factory, 0)
        assert "再跑一次" in factory.created[0].prompts[0]


# --- 持久化内容完整 ---


def test_restart_delivery_uses_persisted_content_attachments_and_settings(
    settings: Settings, tmp_path: Path
) -> None:
    with _app(settings, tmp_path, behavior=_hold_behavior, suffix="-old") as (
        old_client,
        old_factory,
        enabled,
    ):
        upload = old_client.post(
            f"{PREFIX}/uploads",
            params={"name": "需求说明.txt", "mime": "text/plain"},
            content="附件正文".encode(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert upload.status_code == 200, upload.text
        upload_id = upload.json()["data"]["id"]

        task = _create(old_client, "持久化内容")
        first = old_client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": "第一轮", "target": "agent"},
        )
        assert first.status_code == 202
        _wait_harnesses(old_factory, 1)

        queued = old_client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={
                "content": "带附件和设置的待发送消息",
                "target": "agent",
                "attachment_ids": [upload_id],
                "skill": "auto",
                "connectors": ["auto", "mcp-calendar"],
                "execution": {"thinking": "none"},
            },
        )
        assert queued.status_code == 202, queued.text
        message_id = queued.json()["data"]["message"]["id"]
        stored_payload = queued.json()["data"]["message"]["payload"]
        assert stored_payload["attachment_ids"] == [upload_id]
        assert stored_payload["skill"] == "auto"
        assert stored_payload["connectors"] == ["auto", "mcp-calendar"]
        assert stored_payload["execution"] == {"thinking": "none"}

        with _app(enabled, tmp_path, suffix="-new", startup_recovery=False) as (
            new_client,
            new_factory,
            _,
        ):
            _wait_until(
                lambda: _status_in_db(enabled, message_id) == "pending_send",
                label="重启后待发送",
            )
            old_factory.created[0].cancel_event.set()
            _wait_until(
                lambda: (
                    new_client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["status"]
                    in {"completed", "failed", "cancelled"}
                ),
                label="旧 Run 收尾",
            )

            response = new_client.post(f"{PREFIX}/tasks/{task['id']}/messages/{message_id}/deliver")
            assert response.status_code == 202, response.text
            _wait_prompts(new_factory, 0)
            prompt = new_factory.created[0].prompts[0]
            assert "带附件和设置的待发送消息" in prompt
            assert "需求说明.txt" in prompt  # 附件清单仍能还原

            # payload 原样保留 skill / connectors / execution（不写服务器路径）。
            persisted = _message_by_content(new_client, task["id"], "带附件和设置的待发送消息")
            assert persisted["payload"]["skill"] == "auto"
            assert persisted["payload"]["connectors"] == ["auto", "mcp-calendar"]
            assert persisted["payload"]["execution"] == {"thinking": "none"}
            assert persisted["delivery_status"] == "delivered"
