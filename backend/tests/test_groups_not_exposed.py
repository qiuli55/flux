"""R10 回归：群聊已从产品下线，`/api/v1/groups` 不再挂载给任何客户端。"""

from __future__ import annotations

from fastapi.testclient import TestClient

PREFIX = "/api/v1"


def test_groups_api_is_not_mounted(client: TestClient) -> None:
    response = client.get(f"{PREFIX}/groups")
    assert response.status_code == 404
