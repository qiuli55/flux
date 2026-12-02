"""BE-01 裁定 6：本包新增日志不得输出完整邮箱。

用 caplog（DEBUG、根 logger）走一遍本包新增流程：创建（description / title 含邮箱）、
重命名、发送消息（target=agent / assistant，正文含邮箱）、client_message_id 冲突、
取消、handoff、上传（文件名含邮箱）、/deliver、附件过期 410。

断言所有日志记录的完整文本（含异常信息）里不出现 ``alice@example.com``。
本包新增日志只记 id / 状态 / 数量 / 错误码，不记用户输入文本。
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import traceback
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime.dsh_client import FluxDshClient
from flux.main import create_app
from tests.fakes import DshBehavior, FakeDshHarnessFactory, default_dsh_behavior

PREFIX = "/api/v1"
EMAIL = "alice@example.com"


@pytest.fixture(autouse=True)
def _schema(db_schema: None) -> None:
    """本模块自建 app 实例（fake DSH），显式声明建表依赖。"""


def _create(client: TestClient, description: str, **extra: Any) -> dict:
    response = client.post(
        f"{PREFIX}/tasks", json={"description": description, "start": False, **extra}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _messages(client: TestClient, task_id: str) -> list[dict]:
    return client.get(f"{PREFIX}/tasks/{task_id}/messages", params={"limit": 200}).json()["data"]


def _wait_messages(client: TestClient, task_id: str, count: int) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if len(_messages(client, task_id)) >= count:
            return
        time.sleep(0.01)


@contextmanager
def _app(
    settings: Settings, tmp_path: Path, *, behavior: DshBehavior = default_dsh_behavior
) -> Iterator[tuple[TestClient, Settings]]:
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
            yield client, enabled
        finally:
            for harness in factory.created:
                harness.cancel_event.set()


def _db_path(settings: Settings) -> str:
    return settings.database_url.split("///", 1)[1]


def _insert_pending_message(settings: Settings, task_id: str, content: str) -> str:
    """直接落一条 pending_send 消息，避免触发助手回复把任务推进 running。"""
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
            "delivery_status) VALUES (?, ?, ?, 'user', 'text', ?, NULL, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'pending_send')",
            (message_id.hex, task_hex, seq, content),
        )
        connection.commit()
    return str(message_id)


def _upload(client: TestClient, name: str) -> dict:
    response = client.post(
        f"{PREFIX}/uploads",
        params={"name": name, "mime": "text/plain"},
        content=b"content",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _expire(client: TestClient, upload_id: str) -> None:
    meta = Path(client.app.state.container.settings.uploads_dir) / upload_id / "meta.json"
    raw = json.loads(meta.read_text(encoding="utf-8"))
    raw["expires_at"] = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    meta.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")


def _record_text(record: logging.LogRecord) -> str:
    text = record.getMessage()
    if record.exc_info:
        text += "".join(traceback.format_exception(*record.exc_info))
    return text


def test_new_logs_never_contain_full_email(
    settings: Settings, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with _app(settings, tmp_path) as (client, enabled):
        # create_app 会调用 configure_logging() 重置根 logger 的 handlers（pytest 的
        # caplog handler 也会被移除）。这里在 app 建好之后把它接回去，确保捕获的是
        # 真实运行日志，而不是一个永远为空的记录列表。
        root = logging.getLogger()
        if caplog.handler not in root.handlers:
            root.addHandler(caplog.handler)
        caplog.set_level(logging.DEBUG)

        # 创建：description / title 都含邮箱。
        task = _create(
            client,
            f"帮 {EMAIL} 整理邮件",
            title=f"{EMAIL} 的对话",
        )
        # 重命名：标题含邮箱。
        renamed = client.patch(f"{PREFIX}/tasks/{task['id']}", json={"title": f"改名 {EMAIL}"})
        assert renamed.status_code == 200, renamed.text

        # target=assistant：正文含邮箱，后台回复。
        assistant = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": f"给 {EMAIL} 回信", "target": "assistant"},
        )
        assert assistant.status_code == 202, assistant.text
        _wait_messages(client, task["id"], 2)

        # target=agent：正文含邮箱，fake Run 正常完成。
        agent = client.post(
            f"{PREFIX}/tasks/{task['id']}/messages",
            json={"content": f"执行 {EMAIL} 的任务", "target": "agent"},
        )
        assert agent.status_code == 202, agent.text
        time.sleep(0.1)

        # client_message_id 冲突：两条正文都含邮箱（用独立对话，避免受上一轮终态影响）。
        conflict_task = _create(client, f"冲突 {EMAIL}")
        client_message_id = str(uuid.uuid4())
        first = client.post(
            f"{PREFIX}/tasks/{conflict_task['id']}/messages",
            json={"content": f"第一条 {EMAIL}", "client_message_id": client_message_id},
        )
        assert first.status_code == 200, first.text
        conflict = client.post(
            f"{PREFIX}/tasks/{conflict_task['id']}/messages",
            json={"content": f"换了内容 {EMAIL}", "client_message_id": client_message_id},
        )
        assert conflict.status_code == 409

        # 取消：另一条独立对话。
        cancelled = _create(client, f"取消 {EMAIL}")
        assert client.post(f"{PREFIX}/tasks/{cancelled['id']}/cancel").status_code == 200

        # handoff：对话里已有含邮箱的消息。
        handoff = client.post(f"{PREFIX}/tasks/{task['id']}/handoff")
        assert handoff.status_code == 200, handoff.text

        # 上传：文件名含邮箱。
        _upload(client, f"{EMAIL}.txt")

        # /deliver：模拟上一进程留下的 pending_send。
        deliver_task = _create(client, f"待发送 {EMAIL}")
        message_id = _insert_pending_message(enabled, deliver_task["id"], f"继续发送 {EMAIL}")
        delivered = client.post(
            f"{PREFIX}/tasks/{deliver_task['id']}/messages/{message_id}/deliver"
        )
        assert delivered.status_code == 202, delivered.text
        time.sleep(0.1)

        # 附件过期 410。
        expired = _upload(client, f"过期 {EMAIL}.txt")
        _expire(client, expired["id"])
        rejected = client.post(
            f"{PREFIX}/tasks",
            json={
                "description": f"过期附件 {EMAIL}",
                "attachment_ids": [expired["id"]],
            },
        )
        assert rejected.status_code == 410

    # 只审计本仓库自己的日志：aiosqlite / httpx 在 DEBUG 下会打印 SQL 参数
    # （那属于第三方驱动的调试日志，不是本包新增的 logger.* 调用）。
    app_records = [record for record in caplog.records if record.name.startswith("flux.")]

    # 先证明捕获链路生效：/deliver 成功会写一条只含 id 的 INFO 日志。
    assert any("task.message_delivered" in _record_text(record) for record in app_records), (
        "caplog 没有捕获到本包新增日志，隐私断言会变成空转"
    )

    offenders = [
        (record.name, record.pathname, record.lineno, _record_text(record))
        for record in app_records
        if EMAIL in _record_text(record)
    ]
    assert not offenders, f"日志里出现了完整邮箱：{offenders}"
