"""BE-01 任务投影与对话接口扩展：投影、列表、重命名、创建、取消、交接、上传。

覆盖验收口径：
- AC-API-054（OpenAPI 与信封由 test_openapi_contract / 各响应断言覆盖）；
- AC-API-055（最后消息摘要经过同一打码投影）；
- AC-API-053（/cancel 的 expected_* 并发校验）；
- AC-CH-011（重命名）、AC-CH-014（按最近活动排序）；
- AC-PA-015（运行中 /handoff 返回 snapshot_seq 且不影响原轮次）。
"""

from __future__ import annotations

import asyncio
import uuid

from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.attachment_store import resolve_upload
from flux.core.task_engine.repository import MessageDraft
from flux.enums import TaskStatus

PREFIX = "/api/v1"

#: test_context_redact 同款虚构 JWT（header 是 JSON，redact 才认）
_JWT = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    ".eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0"
    ".dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U"
)

BE01_PROJECTION_KEYS = {
    "title",
    "updated_at",
    "last_message_preview",
    "state_version",
    "run_status",
    "last_progress_at",
    "execution",
    "pending_execution",
    "device_id",
    "liveness",
}


def _create(client: TestClient, description: str = "整理访谈记录", **extra) -> dict:
    response = client.post(f"{PREFIX}/tasks", json={"description": description, **extra})
    assert response.status_code == 200, response.text
    return response.json()["data"]


# --- 任务投影字段 ---


def test_projection_contains_all_be01_fields(client: TestClient) -> None:
    task = _create(client, description="把访谈整理成一页文档")

    assert set(task) >= BE01_PROJECTION_KEYS
    # 未设置 title 时回填 description 截断（不改库里的 description）
    assert task["title"] == "把访谈整理成一页文档"
    assert task["description"] == "把访谈整理成一页文档"
    assert task["state_version"] == 1
    assert task["updated_at"]
    assert task["liveness"] in {"active", "idle"}
    assert task["run_status"] is None
    assert task["last_progress_at"] is None
    assert isinstance(task["device_id"], str)
    assert task["execution"] == {
        "agent": "dsh",
        "source_id": "native",
        "model": None,
        "thinking": "none",
    }
    assert task["pending_execution"] is None


def test_last_message_preview_is_redacted_and_bounded(client: TestClient) -> None:
    task = _create(client)
    container = client.app.state.container
    secret = "sk-" + "a1b2c3d4e5f6g7h8"
    text = f"请记住 {secret} 和 {_JWT}：" + "很长的正文" * 40

    async def _seed() -> None:
        await container.task_repo.add_messages(
            uuid.UUID(task["id"]), [MessageDraft(role="user", content=text)]
        )

    asyncio.run(_seed())
    preview = client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["last_message_preview"]
    assert len(preview) <= 80
    assert secret not in preview
    assert _JWT not in preview
    assert "eyJ" not in preview
    assert "[REDACTED" in preview


def test_liveness_only_active_or_idle(client: TestClient) -> None:
    task = _create(client)
    assert client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["liveness"] == "idle"
    container = client.app.state.container
    asyncio.run(container.task_repo.set_status(uuid.UUID(task["id"]), TaskStatus.RUNNING))
    assert client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]["liveness"] == "active"


# --- GET /tasks 扩展 ---


def test_list_tasks_default_keeps_created_desc_and_metadata_count(client: TestClient) -> None:
    first = _create(client, "甲")
    second = _create(client, "乙")
    body = client.get(f"{PREFIX}/tasks").json()
    assert [item["id"] for item in body["data"]] == [second["id"], first["id"]]
    assert body["metadata"] == {"count": 2}


def test_list_tasks_sort_updated_desc(client: TestClient) -> None:
    first = _create(client, "甲")
    second = _create(client, "乙")
    container = client.app.state.container

    async def _touch(task_id: str) -> None:
        await container.task_repo.add_messages(
            uuid.UUID(task_id), [MessageDraft(role="user", content="刚发了一句")]
        )

    # 先给甲发消息，再给乙发消息 → 乙最近活动，排在甲前面。
    asyncio.run(_touch(first["id"]))
    asyncio.run(_touch(second["id"]))
    listed = client.get(f"{PREFIX}/tasks", params={"sort": "updated_desc"}).json()["data"]
    assert [item["id"] for item in listed[:2]] == [second["id"], first["id"]]


def test_list_tasks_q_matches_title_description_and_last_preview(client: TestClient) -> None:
    titled = _create(client, "普通描述")
    described = _create(client, "季度复盘材料")
    with_message = _create(client, "第三段对话")
    client.patch(f"{PREFIX}/tasks/{titled['id']}", json={"title": "火星计划"})
    container = client.app.state.container
    asyncio.run(
        container.task_repo.add_messages(
            uuid.UUID(with_message["id"]),
            [MessageDraft(role="user", content="这里提到了土星探测器")],
        )
    )

    assert [
        item["id"] for item in client.get(f"{PREFIX}/tasks", params={"q": "火星"}).json()["data"]
    ] == [titled["id"]]
    assert [
        item["id"]
        for item in client.get(f"{PREFIX}/tasks", params={"q": "季度复盘"}).json()["data"]
    ] == [described["id"]]
    assert [
        item["id"] for item in client.get(f"{PREFIX}/tasks", params={"q": "土星"}).json()["data"]
    ] == [with_message["id"]]


def test_list_tasks_page_token_roundtrip(client: TestClient) -> None:
    ids = [_create(client, f"对话 {index}")["id"] for index in range(5)]

    first = client.get(f"{PREFIX}/tasks", params={"sort": "updated_desc", "limit": 2}).json()
    assert len(first["data"]) == 2
    token = first["metadata"]["next_page_token"]
    assert token

    second = client.get(
        f"{PREFIX}/tasks",
        params={"sort": "updated_desc", "limit": 2, "page_token": token},
    ).json()
    assert len(second["data"]) == 2
    assert second["metadata"]["next_page_token"]

    third = client.get(
        f"{PREFIX}/tasks",
        params={
            "sort": "updated_desc",
            "limit": 2,
            "page_token": second["metadata"]["next_page_token"],
        },
    ).json()
    assert len(third["data"]) == 1
    assert third["metadata"]["next_page_token"] is None

    seen = [item["id"] for item in first["data"] + second["data"] + third["data"]]
    assert sorted(seen) == sorted(ids)
    assert len(seen) == len(set(seen))


def test_list_tasks_rejects_invalid_sort_and_page_token(client: TestClient) -> None:
    assert client.get(f"{PREFIX}/tasks", params={"sort": "name"}).status_code == 400
    assert client.get(f"{PREFIX}/tasks", params={"page_token": "!!!"}).status_code == 400


# --- PATCH /tasks/{id} ---


def test_rename_task_success_and_validation(client: TestClient) -> None:
    task = _create(client, "旧名字")
    renamed = client.patch(f"{PREFIX}/tasks/{task['id']}", json={"title": "新名字"})
    assert renamed.status_code == 200, renamed.text
    body = renamed.json()["data"]
    assert body["title"] == "新名字"
    # 只改标题，不改首条需求
    assert body["description"] == "旧名字"

    assert client.patch(f"{PREFIX}/tasks/{task['id']}", json={"title": ""}).status_code == 422
    assert client.patch(f"{PREFIX}/tasks/{task['id']}", json={"title": "   "}).status_code == 422
    assert client.patch(f"{PREFIX}/tasks/{task['id']}", json={"title": "x" * 65}).status_code == 422
    assert (
        client.patch(f"{PREFIX}/tasks/{uuid.uuid4()}", json={"title": "不存在"}).status_code == 404
    )


# --- POST /tasks 扩展 ---


def test_create_task_title_execution_and_idempotency(client: TestClient) -> None:
    operation_id = str(uuid.uuid4())
    payload = {
        "description": "幂等创建",
        "title": "幂等对话",
        "client_operation_id": operation_id,
        "execution": {"thinking": "none"},
    }
    first = client.post(f"{PREFIX}/tasks", json=payload)
    assert first.status_code == 200, first.text
    second = client.post(f"{PREFIX}/tasks", json=payload)
    assert second.status_code == 200, second.text
    assert second.json()["data"]["id"] == first.json()["data"]["id"]
    assert first.json()["data"]["title"] == "幂等对话"

    conflict = client.post(
        f"{PREFIX}/tasks",
        json={**payload, "description": "换了内容"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "operation_conflict"


def test_create_task_execution_validation(client: TestClient) -> None:
    # dsh 只支持开启 / 关闭，不支持「高」档
    unsupported = client.post(
        f"{PREFIX}/tasks",
        json={"description": "思考档位", "execution": {"thinking": "high"}},
    )
    assert unsupported.status_code == 422
    invalid_source = client.post(
        f"{PREFIX}/tasks",
        json={"description": "来源", "execution": {"source_id": "account:claude"}},
    )
    assert invalid_source.status_code == 400


# --- /cancel 并发校验 ---


def test_cancel_expected_run_and_state_version(client: TestClient) -> None:
    task = _create(client)
    task_uuid = uuid.UUID(task["id"])
    container = client.app.state.container

    run_changed = client.post(
        f"{PREFIX}/tasks/{task['id']}/cancel",
        json={"expected_run_id": "not-the-current-run"},
    )
    assert run_changed.status_code == 409
    assert run_changed.json()["code"] == "run_changed"

    state_changed = client.post(
        f"{PREFIX}/tasks/{task['id']}/cancel",
        json={"expected_state_version": int(task["state_version"]) + 5},
    )
    assert state_changed.status_code == 409
    assert state_changed.json()["code"] == "state_changed"

    # 不带并发字段仍保持原有取消行为
    cancelled = client.post(f"{PREFIX}/tasks/{task['id']}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["data"]["status"] == "cancelled"
    assert int(cancelled.json()["data"]["state_version"]) > int(task["state_version"])
    assert asyncio.run(container.task_repo.get(task_uuid)).status == "cancelled"


# --- /handoff 运行中 ---


def test_handoff_running_returns_snapshot_seq_without_stopping(client: TestClient) -> None:
    task = _create(client, "运行中开副本")
    task_uuid = uuid.UUID(task["id"])
    container = client.app.state.container

    async def _seed() -> None:
        await container.task_repo.add_messages(
            task_uuid,
            [
                MessageDraft(role="user", content="第一句需求"),
                MessageDraft(role="assistant", content="收到，我理解如下"),
            ],
        )
        await container.task_repo.set_status(task_uuid, TaskStatus.RUNNING)

    asyncio.run(_seed())
    response = client.post(f"{PREFIX}/tasks/{task['id']}/handoff")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["snapshot_seq"] == 2
    assert data["from_task_id"] == task["id"]
    # 原任务仍在运行：运行中也只读快照，不停止轮次
    assert asyncio.run(container.task_repo.get(task_uuid)).status == "running"


# --- task_state 事件 ---


def test_cancel_publishes_task_state_event(client: TestClient) -> None:
    task = _create(client)
    assert client.post(f"{PREFIX}/tasks/{task['id']}/cancel").status_code == 200

    events = client.get(f"{PREFIX}/tasks/{task['id']}/events", params={"after_seq": 0}).json()[
        "data"
    ]
    states = [event for event in events if event["type"] == "task_state"]
    assert states
    state = states[-1]["data"]["task"]
    assert state["liveness"] in {"active", "idle"}
    assert state["state_version"] >= 2
    assert state["status"] == "cancelled"


# --- POST /uploads ---


def test_upload_response_hides_path_and_exposes_expiry(client: TestClient) -> None:
    response = client.post(
        f"{PREFIX}/uploads",
        params={"name": "报告.txt", "mime": "text/plain"},
        content=b"hello",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert "path" not in data
    assert data["expires_at"]
    # 内部仍能按 id 还原绝对路径（Agent 读文件链路不受影响）
    settings: Settings = client.app.state.container.settings
    uploaded = resolve_upload(settings, data["id"])
    assert uploaded is not None and uploaded.path
