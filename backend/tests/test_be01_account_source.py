"""BE-01 裁定 5：本包暂不动 ``account:``。

产品裁定：#79 与 #81 谁后合并，谁负责补上 ``account:{id}``，并把
``source_removed``、``auth_expired`` 的 422 硬拒接到 execution 上；本包暂不处理。
当前行为固定为：``execution.source_id`` 仍只接受 ``native`` / ``key:{id}``，
``account:{id}`` 返回 400，且错误响应不回显请求正文里的敏感内容。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

PREFIX = "/api/v1"

#: 典型密钥形态：确认拒绝 account: 时不会顺手把请求正文回显出来。
_SECRET = "sk-ant-api03-" + "A1b2C3d4E5f6G7h8" * 4


def test_create_task_rejects_account_source_id(client: TestClient) -> None:
    response = client.post(
        f"{PREFIX}/tasks",
        json={
            "description": f"用账号执行 {_SECRET}",
            "execution": {"source_id": "account:abc"},
        },
    )
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "bad_request"
    # details 只带原值本身（客户端需要知道哪个字段不合法）。
    assert body["data"]["source_id"] == "account:abc"
    assert _SECRET not in response.text


def test_message_rejects_account_source_id(client: TestClient) -> None:
    task = client.post(f"{PREFIX}/tasks", json={"description": "普通对话", "start": False})
    assert task.status_code == 200, task.text
    task_id = task.json()["data"]["id"]

    response = client.post(
        f"{PREFIX}/tasks/{task_id}/messages",
        json={
            "content": f"用账号执行 {_SECRET}",
            "target": "agent",
            "execution": {"source_id": "account:abc"},
        },
    )
    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "bad_request"
    assert body["data"]["source_id"] == "account:abc"
    assert _SECRET not in response.text
