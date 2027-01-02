"""Task 创建幂等性测试（丢回执重试去重）。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

PREFIX = "/api/v1"


def test_create_task_same_client_request_id_returns_same_task(client: TestClient) -> None:
    req_id = f"req-{uuid.uuid4()}"
    first = client.post(
        f"{PREFIX}/tasks",
        json={"description": "帮我检查日志", "start": False, "client_request_id": req_id},
    )
    assert first.status_code == 200
    first_id = first.json()["data"]["id"]

    second = client.post(
        f"{PREFIX}/tasks",
        json={"description": "帮我检查日志", "start": False, "client_request_id": req_id},
    )
    assert second.status_code == 200
    assert second.json()["data"]["id"] == first_id

    listed = client.get(f"{PREFIX}/tasks")
    assert listed.status_code == 200
    ids = [t["id"] for t in listed.json()["data"]]
    assert ids.count(first_id) == 1
    assert len(ids) == 1


def test_create_task_idempotency_key_header_deduplicates(client: TestClient) -> None:
    req_id = f"hdr-{uuid.uuid4()}"
    first = client.post(
        f"{PREFIX}/tasks",
        headers={"Idempotency-Key": req_id},
        json={"description": "同一内容重试", "start": False},
    )
    assert first.status_code == 200
    first_id = first.json()["data"]["id"]

    second = client.post(
        f"{PREFIX}/tasks",
        headers={"Idempotency-Key": req_id},
        json={"description": "同一内容重试", "start": False},
    )
    assert second.status_code == 200
    assert second.json()["data"]["id"] == first_id


def test_create_task_different_client_request_id_creates_distinct_tasks(client: TestClient) -> None:
    first = client.post(
        f"{PREFIX}/tasks",
        json={
            "description": "同一句话发两次",
            "start": False,
            "client_request_id": f"a-{uuid.uuid4()}",
        },
    )
    second = client.post(
        f"{PREFIX}/tasks",
        json={
            "description": "同一句话发两次",
            "start": False,
            "client_request_id": f"b-{uuid.uuid4()}",
        },
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["data"]["id"] != second.json()["data"]["id"]
