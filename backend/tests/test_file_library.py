"""只读文件库（R7）：索引范围、来源、缺失、只读边界与 Agent 工具面。"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from flux.core.attachment_store import resolve_upload
from flux.core.file_library import is_library_file
from flux.core.mcp.auth import AgentIdentity
from flux.core.mcp.tools import ALL_TOOLS
from flux.core.mcp.tools.base import ToolContext
from flux.core.mcp.tools.delivery_tools import file_deliver
from flux.enums import DshRunStatus

PREFIX = "/api/v1"


def _upload(client: TestClient, name: str, body: bytes, mime: str = "") -> dict:
    response = client.post(
        f"{PREFIX}/uploads",
        params={"name": name, "mime": mime},
        content=body,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _internal_path(client: TestClient, upload_id: str) -> str:
    """HTTP 响应不再返回服务器路径；按 id 从内部存储还原。"""
    uploaded = resolve_upload(client.app.state.container.settings, upload_id)
    assert uploaded is not None
    return uploaded.path


def _task(client: TestClient, attachment_ids: list[str] | None = None) -> str:
    response = client.post(
        f"{PREFIX}/tasks",
        json={"description": "文件库测试", "attachment_ids": attachment_ids or []},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["id"]


def _library(client: TestClient, **params) -> list[dict]:
    response = client.get(f"{PREFIX}/file-library", params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_user_upload_pdf_is_indexed_with_task(client: TestClient) -> None:
    uploaded = _upload(client, "合同.pdf", b"%PDF-1.4 test", "application/pdf")
    task_id = _task(client, [uploaded["id"]])
    rows = _library(client)
    assert len(rows) == 1
    item = rows[0]
    assert item["file_name"] == "合同.pdf"
    assert item["type"] == "pdf"
    assert item["source"] == "user_upload"
    assert item["task_id"] == task_id
    assert item["missing"] is False
    assert item["agent"] == "dsh"

    # 能对上那次对话，且详情与列表一致。
    task = client.get(f"{PREFIX}/tasks/{task_id}").json()["data"]
    assert task["id"] == item["task_id"]
    detail = client.get(f"{PREFIX}/file-library/{item['id']}").json()["data"]
    assert detail["path"] == item["path"]


def test_agent_delivery_is_indexed_as_agent_generated(apply_client: TestClient) -> None:
    client = apply_client
    container = client.app.state.container
    task_id = uuid.UUID(_task(client))
    run_id = uuid.uuid4().hex
    asyncio.run(
        container.run_repo.create(
            run_id=run_id,
            session_id="s",
            instruction="x",
            status=DshRunStatus.RUNNING,
            task_id=task_id,
        )
    )
    source = Path(container.files.workspace_root) / "报告.pdf"
    source.write_bytes(b"%PDF-1.4 delivered")
    identity = AgentIdentity(
        agent_id=str(uuid.uuid4()),
        token_id=str(uuid.uuid4()),
        scopes=frozenset(),
        run_id=run_id,
    )
    ctx = ToolContext(container=container, identity=identity, tool_name="file.deliver")
    result = asyncio.run(file_deliver(ctx, {"paths": ["报告.pdf"], "note": "报告"}))
    assert result["delivered"] is True

    rows = _library(client)
    delivered = [row for row in rows if row["file_name"] == "报告.pdf"]
    assert delivered
    assert delivered[0]["source"] == "agent_generated"
    assert delivered[0]["task_id"] == str(task_id)


def test_non_library_files_are_not_indexed(client: TestClient) -> None:
    for name in ("README.md", "notes.txt", "data.csv", "config.json", "main.py", "pkg.zip"):
        uploaded = _upload(client, name, b"content")
        _task(client, [uploaded["id"]])
    assert _library(client) == []


def test_is_library_file_allow_and_deny() -> None:
    assert is_library_file("报告.pdf", "application/pdf")
    assert is_library_file("表格.xlsx", "")
    assert is_library_file("照片.PNG", "image/png")
    assert is_library_file("录音.mp3", "audio/mpeg")
    assert is_library_file("视频.mp4", "video/mp4")
    assert not is_library_file("README.md", "text/markdown")
    assert not is_library_file("notes.txt", "text/plain")
    assert not is_library_file("data.csv", "text/csv")
    assert not is_library_file("config.json", "application/json")
    assert not is_library_file("main.py", "text/x-python")
    assert not is_library_file("archive.zip", "application/zip")


def test_missing_source_file_is_reported(client: TestClient) -> None:
    uploaded = _upload(client, "会被移走.pdf", b"%PDF-1.4", "application/pdf")
    _task(client, [uploaded["id"]])
    Path(_internal_path(client, uploaded["id"])).unlink()
    rows = _library(client)
    assert rows[0]["missing"] is True
    assert "不在磁盘" in (rows[0]["missing_reason"] or "")
    detail = client.get(f"{PREFIX}/file-library/{rows[0]['id']}").json()["data"]
    assert detail["missing"] is True
    preview = client.get(f"{PREFIX}/file-library/{rows[0]['id']}/preview")
    assert preview.status_code == 404
    assert "不在磁盘" in preview.json()["message"]


def test_filters_by_type_source_and_keyword(client: TestClient) -> None:
    pdf = _upload(client, "年度报告.pdf", b"%PDF-1.4", "application/pdf")
    image = _upload(client, "截图.png", b"\x89PNG test", "image/png")
    _task(client, [pdf["id"], image["id"]])
    assert {row["file_name"] for row in _library(client, type="pdf")} == {"年度报告.pdf"}
    assert {row["file_name"] for row in _library(client, type="image")} == {"截图.png"}
    assert _library(client, source="agent_generated") == []
    assert {row["file_name"] for row in _library(client, q="年度")} == {"年度报告.pdf"}


def test_file_library_is_read_only(client: TestClient) -> None:
    uploaded = _upload(client, "只读.pdf", b"%PDF-1.4", "application/pdf")
    _task(client, [uploaded["id"]])
    item_id = _library(client)[0]["id"]
    assert client.delete(f"{PREFIX}/file-library/{item_id}").status_code == 405
    assert client.patch(f"{PREFIX}/file-library/{item_id}", json={}).status_code == 405
    assert client.post(f"{PREFIX}/file-library/{item_id}/rename", json={}).status_code == 404
    assert client.post(f"{PREFIX}/file-library/{item_id}/move", json={}).status_code == 404
    assert client.post(f"{PREFIX}/file-library/{item_id}/save-as", json={}).status_code == 404
    # 详情与源文件都还在，没有被任何写接口影响。
    assert client.get(f"{PREFIX}/file-library/{item_id}").json()["data"]["file_name"] == "只读.pdf"
    assert Path(_internal_path(client, uploaded["id"])).is_file()


def test_no_library_search_tool_is_exposed_to_agents() -> None:
    names = {tool.name for tool in ALL_TOOLS}
    assert not any("library" in name.lower() for name in names)
    assert "file.search" not in names
