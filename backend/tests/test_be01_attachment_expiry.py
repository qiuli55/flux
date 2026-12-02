"""BE-01 裁定 2：附件 7 天 TTL、不做清扫、过期附件访问返回 410。

同时覆盖裁定 1 的服务端部分：``POST /uploads`` 不返回服务器路径，
但内部 ``meta.json`` / ``resolve_upload()`` 仍保留路径供 Agent 使用。
"""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.attachment_store import resolve_upload
from flux.main import create_app

PREFIX = "/api/v1"


def _upload(client: TestClient, name: str, body: bytes = b"content") -> dict:
    response = client.post(
        f"{PREFIX}/uploads",
        params={"name": name, "mime": "text/plain"},
        content=body,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _meta_path(client: TestClient, upload_id: str) -> Path:
    root = Path(client.app.state.container.settings.uploads_dir)
    return root / upload_id / "meta.json"


def _edit_meta(client: TestClient, upload_id: str, mutate) -> None:
    path = _meta_path(client, upload_id)
    raw = json.loads(path.read_text(encoding="utf-8"))
    mutate(raw)
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")


def _expire(client: TestClient, upload_id: str) -> None:
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()

    def mutate(raw: dict) -> None:
        raw["expires_at"] = past

    _edit_meta(client, upload_id, mutate)


def _create(client: TestClient, description: str = "带附件对话", **extra) -> dict:
    response = client.post(f"{PREFIX}/tasks", json={"description": description, **extra})
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _assert_expired(response, upload_id: str, *, client: TestClient) -> None:
    assert response.status_code == 410, response.text
    body = response.json()
    assert body["code"] == "attachment_expired"
    assert "附件已过期" in body["message"]
    # details 只放 upload_id，不带路径 / 文件名。
    assert body["data"] == {"upload_id": upload_id}
    text = response.text
    assert str(client.app.state.container.settings.uploads_dir) not in text
    assert "text/plain" not in text


# --- 裁定 1：上传响应与内部 meta ---


def test_upload_response_has_no_path_and_matches_meta_expiry(client: TestClient) -> None:
    data = _upload(client, "报告.txt", "正文".encode())
    assert "path" not in data
    assert data["expires_at"]

    meta = json.loads(_meta_path(client, data["id"]).read_text(encoding="utf-8"))
    assert "path" in meta  # 内部仍保留给 Agent 读
    assert meta["created_at"] == data["created_at"]
    assert meta["expires_at"] == data["expires_at"]

    # 内部 resolve 仍能还原出真实文件。
    uploaded = resolve_upload(client.app.state.container.settings, data["id"])
    assert uploaded is not None
    assert Path(uploaded.path).read_text(encoding="utf-8") == "正文"


# --- 裁定 2：过期 → 410 ---


def test_expired_attachment_rejected_by_create_task(client: TestClient) -> None:
    uploaded = _upload(client, "过期合同.pdf")
    _expire(client, uploaded["id"])

    response = client.post(
        f"{PREFIX}/tasks",
        json={"description": "看合同", "attachment_ids": [uploaded["id"]]},
    )
    _assert_expired(response, uploaded["id"], client=client)


def test_expired_attachment_rejected_by_message(client: TestClient) -> None:
    task = _create(client, "发消息", start=False)
    uploaded = _upload(client, "过期图片.png")
    _expire(client, uploaded["id"])

    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "看图片", "attachment_ids": [uploaded["id"]]},
    )
    _assert_expired(response, uploaded["id"], client=client)


def test_expired_attachment_rejected_by_continue(client: TestClient) -> None:
    task = _create(client, "续跑", start=False)
    assert client.post(f"{PREFIX}/tasks/{task['id']}/cancel").status_code == 200
    uploaded = _upload(client, "过期附录.txt")
    _expire(client, uploaded["id"])

    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/continue",
        json={"content": "接着做", "attachment_ids": [uploaded["id"]]},
    )
    _assert_expired(response, uploaded["id"], client=client)


def test_unexpired_attachment_still_works(client: TestClient) -> None:
    uploaded = _upload(client, "有效附件.txt")
    task = _create(client, "有效附件", start=False, attachment_ids=[uploaded["id"]])
    assert task["id"]
    response = client.post(
        f"{PREFIX}/tasks/{task['id']}/messages",
        json={"content": "再用一次", "attachment_ids": [uploaded["id"]]},
    )
    assert response.status_code == 200, response.text


def test_missing_attachment_stays_422(client: TestClient) -> None:
    response = client.post(
        f"{PREFIX}/tasks",
        json={"description": "不存在", "attachment_ids": [uuid.uuid4().hex]},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert "附件不存在" in response.json()["message"]


def test_ttl_zero_disables_expiry(settings: Settings, db_schema: None, tmp_path: Path) -> None:
    # 先按默认 TTL 上传并写成已过期，再用 TTL=0 的配置打开同一份存储：
    # uploads_ttl_days <= 0 表示不过期，历史 expires_at 不再生效。
    with TestClient(create_app(settings)) as client:
        uploaded = _upload(client, "永不过期.txt")
        _expire(client, uploaded["id"])

    zero = settings.model_copy(update={"uploads_ttl_days": 0})
    app = create_app(zero)
    with TestClient(app) as zero_client:
        response = zero_client.post(
            f"{PREFIX}/tasks",
            json={"description": "TTL 关闭", "attachment_ids": [uploaded["id"]]},
        )
        assert response.status_code == 200, response.text

        fresh = _upload(zero_client, "新上传.txt")
        assert fresh["expires_at"] is None
        meta = json.loads(_meta_path(zero_client, fresh["id"]).read_text(encoding="utf-8"))
        assert meta["expires_at"] is None


def test_legacy_meta_without_expires_at_uses_file_mtime(client: TestClient) -> None:
    uploaded = _upload(client, "旧格式.txt")

    def strip_expiry(raw: dict) -> None:
        raw.pop("created_at", None)
        raw.pop("expires_at", None)

    _edit_meta(client, uploaded["id"], strip_expiry)
    stored = resolve_upload(client.app.state.container.settings, uploaded["id"])
    assert stored is not None
    old = time.time() - 8 * 24 * 3600
    os.utime(stored.path, (old, old))

    response = client.post(
        f"{PREFIX}/tasks",
        json={"description": "旧附件", "attachment_ids": [uploaded["id"]]},
    )
    _assert_expired(response, uploaded["id"], client=client)
