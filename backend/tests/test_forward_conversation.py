"""转发对话上下文附件测试（POST /api/v1/tasks/{task_id}/forward-upload）。"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from flux.core.attachment_store import resolve_upload
from flux.core.task_engine.repository import MessageDraft
from flux.enums import TaskMessageRole

PREFIX = "/api/v1"


def test_forward_task_upload_exports_redacted_markdown_and_attaches_to_new_task(
    client: TestClient,
) -> None:
    created = client.post(
        f"{PREFIX}/tasks",
        json={"description": "排查支付回调超时", "start": False},
    )
    assert created.status_code == 200
    source_id = created.json()["data"]["id"]

    container = client.app.state.container
    asyncio.run(
        container.task_repo.add_messages(
            uuid.UUID(source_id),
            [
                MessageDraft(role=TaskMessageRole.USER.value, content="先看 webhook 日志"),
                MessageDraft(
                    role=TaskMessageRole.ASSISTANT.value,
                    kind="handoff",
                    content="内部交接卡不应泄露",
                ),
                MessageDraft(
                    role=TaskMessageRole.ASSISTANT.value,
                    content="定位到签名校验超时，附带令牌 sk-secret1234567890abcdef",
                ),
            ],
        )
    )

    forwarded = client.post(f"{PREFIX}/tasks/{source_id}/forward-upload")
    assert forwarded.status_code == 200
    upload = forwarded.json()["data"]
    assert upload["id"]
    assert upload["name"].endswith(".md")
    assert upload["mime"] == "text/markdown"
    assert upload["size"] > 0
    assert upload["source_task_id"] == source_id
    assert upload["up_to_seq"] >= 3

    stored = resolve_upload(container.settings, upload["id"])
    assert stored is not None
    text = Path(stored.path).read_text(encoding="utf-8")
    assert f"截止消息：`#{upload['up_to_seq']}`" in text
    assert "排查支付回调超时" in text
    assert "先看 webhook 日志" in text
    assert "定位到签名校验超时" in text
    assert "内部交接卡不应泄露" not in text
    assert "sk-secret1234567890abcdef" not in text

    # 把转发上下文作为附件挂到新对话
    target = client.post(
        f"{PREFIX}/tasks",
        json={
            "description": "根据转发的对话上下文修复超时",
            "attachment_ids": [upload["id"]],
            "start": False,
        },
    )
    assert target.status_code == 200


def test_task_context_and_delete_purges_all_conversation_context(
    client: TestClient, tmp_path: Path
) -> None:
    created = client.post(
        f"{PREFIX}/tasks",
        json={"description": "秘密测试对话内容 XYZ999", "start": False},
    )
    assert created.status_code == 200
    task_id = created.json()["data"]["id"]
    container = client.app.state.container
    container.settings.dsh_home = str(tmp_path)

    # 1. GET /context 不能因 task.title 抛 AttributeError
    ctx = client.get(f"{PREFIX}/tasks/{task_id}/context")
    assert ctx.status_code == 200

    # 2. 写入对话消息与 sdk-state 目录后删除任务，确认知识库与 sdk-state 彻底清除
    asyncio.run(
        container.task_repo.add_messages(
            uuid.UUID(task_id),
            [MessageDraft(role=TaskMessageRole.USER.value, content="绝密口令 XYZ999")],
        )
    )
    sdk_dir = tmp_path / "sdk-state" / task_id
    sdk_dir.mkdir(parents=True, exist_ok=True)
    (sdk_dir / "session.json").write_text("{}", encoding="utf-8")

    deleted = client.delete(f"{PREFIX}/tasks/{task_id}")
    assert deleted.status_code == 200
    assert not sdk_dir.exists()
    doc = asyncio.run(container.knowledge_repo.get_document("conversation", task_id))
    assert doc is None


def test_all_runtimes_support_key_vault_models() -> None:
    from flux.core.agent_runtime.model_catalog import (
        PROVIDER_ANTHROPIC,
        PROVIDER_OPENAI_COMPATIBLE,
        supports_key,
    )

    assert supports_key("dsh", PROVIDER_OPENAI_COMPATIBLE, base_url="https://api.example.com/v1")
    assert supports_key("codex", PROVIDER_OPENAI_COMPATIBLE, base_url="https://api.example.com/v1")
    assert supports_key(
        "opencode", PROVIDER_OPENAI_COMPATIBLE, base_url="https://api.example.com/v1"
    )
    assert supports_key(
        "claude-code",
        PROVIDER_OPENAI_COMPATIBLE,
        anthropic_base_url="https://api.example.com/anthropic",
    )
    assert supports_key("claude-code", PROVIDER_ANTHROPIC)
    assert supports_key(
        "copilot", PROVIDER_OPENAI_COMPATIBLE, base_url="https://api.example.com/v1"
    )


def test_forward_whole_history_has_seekable_sections(client):
    import re

    task_id = client.post(
        f"{PREFIX}/tasks", json={"description": "旧记录\n早期细节", "start": False}
    ).json()["data"]["id"]
    container = client.app.state.container
    asyncio.run(
        container.task_repo.add_messages(
            uuid.UUID(task_id),
            [MessageDraft(role="user", content=f"历史记录 {i:04d}\n下一行") for i in range(521)],
        )
    )
    upload = client.post(f"{PREFIX}/tasks/{task_id}/forward-upload").json()["data"]
    stored = resolve_upload(container.settings, upload["id"])
    text = Path(stored.path).read_text(encoding="utf8")
    assert "早期细节" in text
    index, body = text.split("## 对话记录\n", 1)
    assert re.findall(r"历史记录 (\d+)", body) == [f"{i:04d}" for i in range(521)]
    lines = text.splitlines()
    ranges = re.findall(r"#(\d+)–#(\d+) · L(\d+)–L(\d+)", index)
    assert len(ranges) >= 14
    for first, last, start, end in ranges:
        assert lines[int(start) - 1].endswith(f"(#{first})")
        assert f"(#{last})" in "\n".join(lines[int(start) - 1 : int(end)])
