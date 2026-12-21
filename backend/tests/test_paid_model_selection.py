"""内置模型（付费来源）的本地契约测试。

对应主文档 §7.1 / §7.4 / §8.1 与验收矩阵 F01、F05、F07、F08、F09：

- F01：历史库升级后来源保留，无一变成 `flux`，失效 Key 不回落；
- 三种来源参数混用被拒；`flux` 带 `key_id` 被拒；缺来源的历史请求按原契约；
- 版本冲突：两个写请求同时到达，一个成功、一个 409 且返回当前版本；
- 运行中切换被拒；
- 轮次受理幂等：同号同参返回原结果、不新增消息与 Run；异参 409；
- 能力接口只报真实能力；
- 共享启动层拦截：团队 / 自动化路径下未授权付费 Run 被拒；
- `ModelChannel` 序列化结果不含任何密钥 / 授权原文。
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
import sys
import uuid
from dataclasses import asdict
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.commerce import selection as selection_module
from flux.core.commerce.device_keys import DeviceKey, sign_headers
from flux.core.commerce.local_adapter import (
    AdapterBinding,
    AdapterScope,
    assert_channel_is_restricted,
    build_restricted_channel,
)
from flux.core.commerce.service import CommerceService
from flux.core.commerce.turns import TurnRequest
from flux.db.session import create_engine
from flux.enums import ModelSource, SelectionState, TaskStatus
from flux.main import create_app
from flux.models import Base

PREFIX = "/api/v1"
BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 模拟商品（与 `flux.cloud.commerce.MOCK_OFFER` 同形，数值仅供测试）
OFFER = {
    "model_source": "flux",
    "model": "demo-code",
    "offer_id": "offer_demo",
    "price_version": "pv_1",
}


def _commerce_settings(tmp_path: Path) -> Settings:
    """打开内置模型的测试配置：SDK 执行后端 + 模拟云端 + 固定设备标识。"""
    tmp_path.mkdir(parents=True, exist_ok=True)
    return Settings(
        env="test",
        log_level="WARNING",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'commerce.db'}",
        memory_cloud_sync=False,
        billing_cloud_sync=False,
        context_cloud_sync=False,
        supervisor_worker_enabled=False,
        knowledge_enabled=False,
        knowledge_worker_enabled=False,
        automation_scheduler_enabled=False,
        key_vault_secret="flux-test-key-vault-secret",
        key_vault_key_file=str(tmp_path / "key-vault.key"),
        auth_token=None,
        desktop_control_token=None,
        workspace_root=None,
        cloud_secret_key=None,
        cloud_login_required=False,
        uploads_dir=str(tmp_path / "uploads"),
        billing_plans_file="",
        billing_prices_file="",
        commerce_enabled=True,
        commerce_catalog_enabled=True,
        commerce_cloud_mock=True,
        commerce_device_id="device_demo",
        commerce_device_key_file=str(tmp_path / "commerce-device.json"),
        sdk_enabled_runtimes="opencode",
    )


def _create_schema(settings: Settings) -> None:
    """建表：本文件直接构造 Settings，不依赖 conftest 的 db_schema 夹具。"""
    engine = create_engine(settings.database_url)

    async def _create() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    try:
        asyncio.run(_create())
    finally:
        asyncio.run(engine.dispose())


def _client(settings: Settings) -> TestClient:
    _create_schema(settings)
    return TestClient(create_app(settings))


def _create_key(client: TestClient, **overrides: object) -> dict:
    body = {
        "name": f"key-{uuid.uuid4().hex[:8]}",
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com",
        "api_key": "sk-test-12345678",
        "models": ["deepseek-v4-pro"],
    }
    body.update(overrides)
    response = client.post(f"{PREFIX}/keys", json=body)
    assert response.status_code == 200, response.text
    return response.json()["data"]


# --- F01：历史库升级 ---


def test_f01_legacy_upgrade_keeps_sources_and_never_invents_flux(tmp_path: Path) -> None:
    """历史任务：有 api_key_id → byok、无 → native、无一变为 flux，失效 Key 不回落。"""
    db_path = tmp_path / "legacy.db"
    url = f"sqlite+aiosqlite:///{db_path}"
    upgrade = [
        sys.executable,
        "-m",
        "alembic",
        "-c",
        str(BACKEND_ROOT / "alembic.ini"),
        "-x",
        f"db_url={url}",
        "upgrade",
    ]
    # 先升到内置模型迁移的前一个版本，构造"升级前"的历史库
    before = subprocess.run(
        [*upgrade, "e3d4c5b6a7f8"], cwd=BACKEND_ROOT, capture_output=True, text=True
    )
    assert before.returncode == 0, before.stderr

    valid_key = uuid.uuid4().hex
    stale_key = uuid.uuid4().hex
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO api_keys (id, name, provider, base_url, anthropic_base_url, wire_api,"
            " models, key_ciphertext, key_hint, enabled, created_at, updated_at)"
            " VALUES (?, 'legacy', 'deepseek', '', '', '', '[]', ?, '', 1,"
            " '2026-12-01 00:00:00', '2026-12-01 00:00:00')",
            (valid_key, b""),
        )
        rows = [
            ("task-byok", valid_key, "deepseek-v4-pro"),
            ("task-native", None, None),
            ("task-stale", stale_key, "gone-model"),
        ]
        for index, (task_id, key_id, model) in enumerate(rows):
            conn.execute(
                "INSERT INTO tasks (id, description, status, priority, decision_mode,"
                " team_mode, permission_mode, thinking_level, origin, avatar_shape,"
                " avatar_color, model, api_key_id, created_at, updated_at)"
                " VALUES (?, ?, 'failed', 100, 'auto', 0, 'normal', 'none', 'chat',"
                " 'circle', 'violet', ?, ?, '2026-12-01 00:00:00', '2026-12-01 00:00:00')",
                (task_id, f"legacy-{index}", model, key_id),
            )
        conn.commit()

    after = subprocess.run([*upgrade, "head"], cwd=BACKEND_ROOT, capture_output=True, text=True)
    assert after.returncode == 0, after.stderr

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = {
            row["id"]: dict(row)
            for row in conn.execute(
                "SELECT id, model, api_key_id, model_source, selection_state, selection_revision"
                " FROM tasks"
            )
        }
        task_count = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        turn_tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN"
                " ('task_turns', 'turn_inference_refs')"
            )
        }

    assert task_count == 3
    assert turn_tables == {"task_turns", "turn_inference_refs"}
    # 有 key → byok；无 key → native；绝无 flux
    assert rows["task-byok"]["model_source"] == "byok"
    assert rows["task-native"]["model_source"] == "native"
    assert rows["task-stale"]["model_source"] == "byok"
    assert all(row["model_source"] != "flux" for row in rows.values())
    # 失效 Key 标为需重选，且不回落成原生（api_key_id 保留原引用以便用户识别）
    assert rows["task-stale"]["selection_state"] == "needs_reselection"
    assert rows["task-stale"]["model"] == "gone-model"
    assert rows["task-byok"]["selection_state"] == "ready"
    assert rows["task-native"]["selection_state"] == "ready"
    assert all(row["selection_revision"] == 1 for row in rows.values())


# --- 三种来源与参数混用 ---


def test_source_arguments_are_mutually_exclusive(tmp_path: Path) -> None:
    """`flux` 带 key_id、`byok` 带商品、`native` 带 key 都被拒绝。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        key = _create_key(client)

        flux_with_key = client.post(
            f"{PREFIX}/tasks",
            json={**OFFER, "description": "x", "start": False, "key_id": key["id"]},
        )
        assert flux_with_key.status_code == 400, flux_with_key.text
        assert flux_with_key.json()["code"] == "source_conflict"

        byok_with_offer = client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "x",
                "start": False,
                "model_source": "byok",
                "model": "deepseek-v4-pro",
                "key_id": key["id"],
                "offer_id": "offer_demo",
            },
        )
        assert byok_with_offer.status_code == 400, byok_with_offer.text
        assert byok_with_offer.json()["code"] == "source_conflict"

        native_with_key = client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "x",
                "start": False,
                "model_source": "native",
                "model": "demo-code",
                "key_id": key["id"],
            },
        )
        assert native_with_key.status_code == 400, native_with_key.text
        assert native_with_key.json()["code"] == "source_conflict"

        flux_without_offer = client.post(
            f"{PREFIX}/tasks",
            json={"description": "x", "start": False, "model_source": "flux", "model": "demo-code"},
        )
        assert flux_without_offer.status_code == 400
        assert flux_without_offer.json()["code"] == "offer_required"


def test_legacy_request_without_source_keeps_original_contract(tmp_path: Path) -> None:
    """缺 `model_source` 的历史请求按原契约解释：有 key → byok，无 key → native。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        key = _create_key(client)
        with_key = client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "老客户端",
                "start": False,
                "model": "deepseek-v4-pro",
                "key_id": key["id"],
            },
        )
        assert with_key.status_code == 200, with_key.text
        body = with_key.json()["data"]
        assert body["model_source"] == "byok"
        assert body["api_key_id"] == key["id"]

        without_key = client.post(f"{PREFIX}/tasks", json={"description": "原生", "start": False})
        assert without_key.status_code == 200
        assert without_key.json()["data"]["model_source"] == "native"

        # 老端没有来源字段却带商品：必须升级，不能被猜成内置付费
        upgrade = client.post(
            f"{PREFIX}/tasks",
            json={"description": "x", "start": False, "offer_id": "offer_demo"},
        )
        assert upgrade.status_code == 409
        assert upgrade.json()["code"] == "upgrade_required"


def test_deleted_key_marks_selection_needs_reselection(tmp_path: Path) -> None:
    """失效 Key 不回落成其它来源：任务标为需重选，来源仍是 byok。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        key = _create_key(client)
        created = client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "用 key",
                "start": False,
                "model_source": "byok",
                "model": "deepseek-v4-pro",
                "key_id": key["id"],
            },
        )
        assert created.status_code == 200, created.text
        task_id = created.json()["data"]["id"]

        assert client.delete(f"{PREFIX}/keys/{key['id']}").status_code == 200
        reloaded = client.get(f"{PREFIX}/tasks/{task_id}").json()["data"]
        assert reloaded["model_source"] == "byok"
        assert reloaded["selection_state"] == "needs_reselection"
        assert reloaded["api_key_id"] is None


# --- 版本冲突与运行中切换 ---


def test_selection_revision_conflict_returns_current_version(tmp_path: Path) -> None:
    """两个写请求同时到达：一个成功、一个 409 且返回当前版本（§7.4）。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        task = _flux_task(client, "切换")
        assert task["selection_revision"] == 1

        first = client.post(
            f"{PREFIX}/tasks/{task['id']}/model",
            json={
                "model_source": "native",
                "model": "",
                "key_id": None,
                "expected_selection_revision": 1,
            },
        )
        assert first.status_code == 200, first.text
        assert first.json()["data"]["selection_revision"] == 2
        assert first.json()["data"]["model_source"] == "native"

        second = client.post(
            f"{PREFIX}/tasks/{task['id']}/model",
            json={
                "model_source": "flux",
                "model": "demo-code",
                "offer_id": "offer_demo",
                "price_version": "pv_1",
                "expected_selection_revision": 1,
            },
        )
        assert second.status_code == 409, second.text
        body = second.json()
        assert body["code"] == "selection_changed"
        current = body["data"]["current_selection"]
        assert current["selection_revision"] == 2
        assert current["model_source"] == "native"


def _flux_task(client: TestClient, description: str) -> dict:
    """建一条内置来源的草稿任务：显式绑定一个 SDK 执行后端，避免落到 DSH。"""
    agent = client.post(
        f"{PREFIX}/agents",
        json={"name": f"flux-{uuid.uuid4().hex[:6]}", "role": "developer", "runtime": "opencode"},
    ).json()["data"]
    created = client.post(
        f"{PREFIX}/tasks",
        json={**OFFER, "description": description, "start": False, "agent_id": agent["id"]},
    )
    assert created.status_code == 200, created.text
    return created.json()["data"]


def test_switch_rejected_while_running(tmp_path: Path) -> None:
    """运行中切换被拒：本轮不能被交给另一个付款方。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        task = _flux_task(client, "运行中")
        task_id = task["id"]
        container = client.app.state.container
        asyncio.run(container.task_repo.set_status(uuid.UUID(task_id), TaskStatus.RUNNING))

        blocked = client.post(
            f"{PREFIX}/tasks/{task_id}/model",
            json={"model_source": "native", "model": "", "expected_selection_revision": 1},
        )
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["code"] == "turn_busy"
        reloaded = client.get(f"{PREFIX}/tasks/{task_id}").json()["data"]
        assert reloaded["model_source"] == "flux"
        assert reloaded["selection_revision"] == 1


def test_switch_rejects_grant_field(tmp_path: Path) -> None:
    """切换阶段不允许携带授权：授权只在真正发送时兑换。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        task_id = _flux_task(client, "切换带授权")["id"]
        rejected = client.post(
            f"{PREFIX}/tasks/{task_id}/model",
            json={
                "model_source": "native",
                "model": "",
                "grant_id": "grant_demo",
                "expected_selection_revision": 1,
            },
        )
        assert rejected.status_code == 400
        assert rejected.json()["code"] == "source_conflict"


# --- 轮次受理幂等 ---


def _terminal_flux_task(client: TestClient, description: str) -> str:
    """建一条内置来源任务并置为终态（续聊只发生在终态对话上）。"""
    task_id = _flux_task(client, description)["id"]
    container = client.app.state.container
    asyncio.run(container.task_repo.set_status(uuid.UUID(task_id), TaskStatus.CANCELLED))
    return task_id


def test_turn_acceptance_is_idempotent(tmp_path: Path) -> None:
    """同 `client_message_id` 重放返回原结果，不新增消息与 Run；异参 409。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        task_id = _terminal_flux_task(client, "首条")
        # 本机没装 OpenCode SDK：把启动替换成假实现，专注验证受理幂等与"只起一次 Run"
        container = client.app.state.container
        starts: list[str] = []

        async def _fake_start(task, confirmation_request=None, **kwargs):  # noqa: ANN001, ANN003, ANN202
            from flux.core.agent_runtime.runtimes.service import RunStartResult

            starts.append(str(task.id))
            return RunStartResult(task=task, run={"run_id": "run-fake"})

        container.task_run_service.start = _fake_start  # type: ignore[method-assign]
        message_id = str(uuid.uuid4())
        payload = {
            "content": "继续检查文档",
            "request_id": message_id,
            "model_source": "flux",
            "selection_revision": 1,
            "grant_id": "grant_continue_demo",
        }

        first = client.post(f"{PREFIX}/tasks/{task_id}/continue", json=payload)
        assert first.status_code == 200, first.text
        first_messages = client.get(f"{PREFIX}/tasks/{task_id}/messages").json()["data"]

        assert len(starts) == 1, "首条消息只应起一个 Run"
        second = client.post(f"{PREFIX}/tasks/{task_id}/continue", json=payload)
        assert second.status_code == 200, second.text
        assert second.json()["data"]["replayed"] is True
        assert len(starts) == 1, "重放不得再起 Run"
        second_messages = client.get(f"{PREFIX}/tasks/{task_id}/messages").json()["data"]
        assert len(second_messages) == len(first_messages)

        conflict = client.post(
            f"{PREFIX}/tasks/{task_id}/continue",
            json={**payload, "content": "换了正文"},
        )
        assert conflict.status_code == 409, conflict.text
        assert conflict.json()["code"] == "request_conflict"
        assert len(client.get(f"{PREFIX}/tasks/{task_id}/messages").json()["data"]) == len(
            first_messages
        )


def test_client_message_id_and_request_id_must_match(tmp_path: Path) -> None:
    """兼容层同时传两个 ID 时必须一致（§7.2）。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        task_id = _terminal_flux_task(client, "ID 一致性")
        mismatch = client.post(
            f"{PREFIX}/tasks/{task_id}/continue",
            json={
                "content": "x",
                "request_id": str(uuid.uuid4()),
                "client_message_id": str(uuid.uuid4()),
            },
        )
        assert mismatch.status_code == 400
        assert mismatch.json()["code"] == "request_conflict"


def test_continue_on_flux_requires_grant(tmp_path: Path) -> None:
    """内置来源续聊必须携带本条授权；缺授权不启动、不落库。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        task_id = _terminal_flux_task(client, "缺授权")
        denied = client.post(
            f"{PREFIX}/tasks/{task_id}/continue",
            json={
                "content": "继续",
                "request_id": str(uuid.uuid4()),
                "model_source": "flux",
                "selection_revision": 1,
            },
        )
        assert denied.status_code == 409, denied.text
        assert denied.json()["code"] == "grant_denied"


# --- 能力接口 ---


def test_capabilities_only_report_real_abilities(tmp_path: Path) -> None:
    """能力接口只报本机真实能力：未开总开关时不声明 flux。"""
    closed = _commerce_settings(tmp_path / "closed").model_copy(
        update={"commerce_enabled": False, "commerce_catalog_enabled": False}
    )
    with _client(closed) as client:
        data = client.get(f"{PREFIX}/commerce/capabilities").json()["data"]
        assert data["contract_version"] == 1
        assert data["supported_sources"] == ["native", "byok"]
        assert "flux" not in data["supported_sources"]
        # runtime_backend 反映节点真实执行后端；付费未开通时协议清单为空
        assert data["supported_wire_apis"] == []
        # 没有持久化排队：能力接口如实声明 False
        assert data["supports_turn_queue"] is False

    opened = _commerce_settings(tmp_path / "open")
    opened.commerce_device_key_file = str(tmp_path / "open" / "device.json")
    with _client(opened) as client:
        data = client.get(f"{PREFIX}/commerce/capabilities").json()["data"]
        assert data["supported_sources"] == ["native", "byok", "flux"]
        assert data["runtime_backend"] == {"opencode": "sdk"}
        # 只声明验证过的协议：Codex 未启用 → 不出现 responses
        assert data["supported_wire_apis"] == ["chat"]
        assert data["device_binding_state"] == "bound"
        assert data["supports_signed_inference"] is True


def test_capabilities_without_device_identity_hide_flux(tmp_path: Path) -> None:
    """没有设备身份时不声明 flux：付费发送需要节点签名。"""
    settings = _commerce_settings(tmp_path).model_copy(update={"commerce_device_id": ""})
    with _client(settings) as client:
        data = client.get(f"{PREFIX}/commerce/capabilities").json()["data"]
        assert "flux" not in data["supported_sources"]
        assert data["device_binding_state"] == "unbound"
        assert data["supports_signed_inference"] is False


# --- 共享启动层拦截 ---


def test_shared_start_layer_blocks_unauthorized_paid_run(tmp_path: Path) -> None:
    """团队 / 自动化路径下未授权付费 Run 被拒（不能只靠 UI 隐藏）。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        container = client.app.state.container
        task_id = uuid.UUID(_flux_task(client, "团队派活")["id"])

        async def _check() -> None:
            task = await container.task_repo.get(task_id)
            with pytest.raises(Exception) as team_error:
                await container.team._ensure_paid_allowed(container, task)  # noqa: SLF001
            assert getattr(team_error.value, "code", "") == "grant_denied"
            with pytest.raises(Exception) as automation_error:
                await container.automations._ensure_paid_allowed(task)  # noqa: SLF001
            assert getattr(automation_error.value, "code", "") == "grant_denied"
            # 自动重试路径直接跳过付费任务，不换 Run 重试
            await container._auto_retry_task(task)  # noqa: SLF001
            fresh = await container.task_repo.get(task_id)
            assert fresh.run_id is None

        asyncio.run(_check())

        # 自动化来源的付费任务在共享启动层被直接拒绝（不依赖调用方自觉）
        async def _blocked_at_start() -> None:
            await container.task_repo.set_status(task_id, TaskStatus.CANCELLED)
            fresh = await container.task_repo.get(task_id)
            fresh.origin = "automation"
            with pytest.raises(Exception) as error:
                await container.task_run_service.start(fresh)
            assert getattr(error.value, "code", "") == "grant_denied"

        asyncio.run(_blocked_at_start())

        # 自备来源不受拦截：同一条闸门对 byok 是空操作
        key = _create_key(client)
        native_task = client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "自备",
                "start": False,
                "model_source": "byok",
                "model": "deepseek-v4-pro",
                "key_id": key["id"],
            },
        ).json()["data"]

        async def _allowed() -> None:
            task = await container.task_repo.get(uuid.UUID(native_task["id"]))
            await container.team._ensure_paid_allowed(container, task)  # noqa: SLF001
            await container.automations._ensure_paid_allowed(task)  # noqa: SLF001

        asyncio.run(_allowed())


def test_builtin_team_workers_get_independent_authorized_turns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty team inherits the built-in selection, including without an execution Agent."""
    settings = _commerce_settings(tmp_path).model_copy(update={"dsh_enabled": True})
    with _client(settings) as client:
        container = client.app.state.container
        created = client.post(
            f"{PREFIX}/tasks",
            json={**OFFER, "description": "内置模型团队", "start": False},
        )
        assert created.status_code == 200, created.text
        parent_id = uuid.UUID(created.json()["data"]["id"])

        async def _check() -> None:
            parent = await container.task_repo.get(parent_id)
            await container.task_repo.set_team_mode(parent_id, True)
            await container.team.update_settings(members=[], max_parallel=2)
            issue = container.commerce.grant_service().issue
            issued = []

            async def record_issue(**kwargs):
                issued.append(kwargs)
                return await issue(**kwargs)

            container.commerce.grant_service().issue = record_issue
            started = []

            async def fake_start(task, **kwargs):
                started.append((task, kwargs))
                await container.task_repo.set_status(task.id, TaskStatus.COMPLETED)
                if task.description.startswith("验证\n"):
                    from flux.core.task_engine.repository import MessageDraft

                    await container.task_repo.add_messages(
                        task.id,
                        [MessageDraft(role="assistant", content="通过", kind="text")],
                    )
                return None

            async def no_monitor(*_args, **_kwargs):
                return None

            container.task_run_service.start = fake_start
            container.team._monitor = no_monitor  # noqa: SLF001
            scheduled = []
            create_task = asyncio.create_task

            def track_task(coro):
                task = create_task(coro)
                scheduled.append(task)
                return task

            monkeypatch.setattr(asyncio, "create_task", track_task)
            job = await container.team.spawn(
                container=container,
                parent_task=parent,
                subtasks=[
                    {"title": "调研", "instruction": "查资料"},
                    {"title": "整理", "instruction": "写摘要"},
                ],
            )
            await asyncio.gather(*scheduled)
            assert len(started) == 2
            assert len(issued) == 2
            assert all(item["max_charge_mu"] == "500000" for item in issued)

            child_ids = [uuid.UUID(member["task_id"]) for member in job.members]
            for child_id in child_ids:
                child = await container.task_repo.get(child_id)
                assert child.agent_id is None
                assert child.model_source == ModelSource.FLUX.value
                assert child.model == OFFER["model"]
                assert child.offer_id == OFFER["offer_id"]
                assert child.price_version == OFFER["price_version"]
                turn = await container.task_repo.find_turn(
                    account_scope="local",
                    device_id="device_demo",
                    client_message_id=f"team:{child_id}",
                )
                assert turn is not None
                grant_id = container.commerce_grants.read(turn)
                assert grant_id and grant_id.startswith("grant_mock_")
                assert turn.grant_ref != grant_id.encode()
                await container.team._ensure_paid_allowed(container, child)  # noqa: SLF001
            assert len(issued) == 2

            child_id = child_ids[0]
            result = await container.team.steer(
                container=container,
                job_id=job.id,
                instruction="补充约束",
                target=str(child_id),
            )
            assert result["resumed"] == [str(child_id)]
            assert len(issued) == 3
            message_id = "team:" + uuid.uuid5(child_id, result["message"]["id"]).hex
            turn = await container.task_repo.find_turn(
                account_scope="local",
                device_id="device_demo",
                client_message_id=message_id,
            )
            assert turn is not None
            assert container.commerce_grants.read(turn)
            messages, _ = await container.task_repo.list_messages(child_id)
            assert any("补充约束" in (message.content or "") for message in messages)
            child = await container.task_repo.get(child_id)
            await container.team._ensure_paid_allowed(  # noqa: SLF001
                container,
                child,
                client_message_id=message_id,
                content="补充约束",
                record_message=True,
            )
            assert len(issued) == 3

            verdict = await container.team._run_verifier(  # noqa: SLF001
                container, job, "两个子任务均已完成"
            )
            assert verdict == "通过"
            assert len(issued) == 4

        asyncio.run(_check())


def test_builtin_team_worker_uses_device_permit_for_personal_gateway(tmp_path: Path) -> None:
    settings = _commerce_settings(tmp_path).model_copy(
        update={
            "dsh_enabled": True,
            "commerce_personal_gateway": True,
            "commerce_cloud_mock": False,
        }
    )
    with _client(settings) as client:
        container = client.app.state.container

        async def _check(monkeypatch) -> None:
            async def fake_catalog(_settings):
                return [
                    {
                        "model_id": "deepseek-v4-pro",
                        "offer_id": OFFER["offer_id"],
                        "price_version": OFFER["price_version"],
                    }
                ]

            monkeypatch.setattr(
                "flux.core.commerce.personal.personal_catalog", fake_catalog
            )
            created = client.post(
                f"{PREFIX}/tasks",
                json={
                    **OFFER,
                    "model": "deepseek-v4-pro",
                    "description": "个人网关团队",
                    "start": False,
                },
            )
            assert created.status_code == 200, created.text
            parent_id = uuid.UUID(created.json()["data"]["id"])
            parent = await container.task_repo.get(parent_id)
            await container.task_repo.set_team_mode(parent_id, True)
            await container.team.update_settings(members=[], max_parallel=1)
            permits = []

            async def fake_permit(_settings, **kwargs):
                permits.append(kwargs)
                return "na_team_permit"

            monkeypatch.setattr(
                "flux.core.commerce.personal.personal_permit", fake_permit
            )

            async def fake_start(task, **_kwargs):
                await container.task_repo.set_status(task.id, TaskStatus.COMPLETED)
                return None

            async def no_monitor(*_args, **_kwargs):
                return None

            container.task_run_service.start = fake_start
            container.team._monitor = no_monitor  # noqa: SLF001
            scheduled = []
            create_task = asyncio.create_task

            def track_task(coro):
                task = create_task(coro)
                scheduled.append(task)
                return task

            monkeypatch.setattr(asyncio, "create_task", track_task)
            job = await container.team.spawn(
                container=container,
                parent_task=parent,
                subtasks=[{"title": "执行", "instruction": "处理子任务"}],
            )
            await asyncio.gather(*scheduled)
            child_id = uuid.UUID(job.members[0]["task_id"])
            assert permits == [
                {
                    "model": "deepseek-v4-pro",
                    "price_version": OFFER["price_version"],
                    "client_message_id": f"team:{child_id}",
                }
            ]
            turn = await container.task_repo.find_turn(
                account_scope="local",
                device_id="device_demo",
                client_message_id=f"team:{child_id}",
            )
            assert turn is not None
            assert container.commerce_grants.read(turn) == "na_team_permit"

        with pytest.MonkeyPatch.context() as monkeypatch:
            asyncio.run(_check(monkeypatch))


def test_builtin_team_worker_starts_through_dsh_runtime(tmp_path: Path) -> None:
    """The real start service resolves the team turn and passes its restricted channel to DSH."""
    from types import SimpleNamespace

    from flux.core.agent_runtime.runtimes.dsh_runtime import DshRuntime

    settings = _commerce_settings(tmp_path).model_copy(update={"dsh_enabled": True})
    with _client(settings) as client:
        container = client.app.state.container
        created = client.post(
            f"{PREFIX}/tasks",
            json={**OFFER, "description": "内置模型 DSH 团队", "start": False},
        )
        assert created.status_code == 200, created.text
        parent_id = uuid.UUID(created.json()["data"]["id"])

        async def _check() -> None:
            parent = await container.task_repo.get(parent_id)
            await container.task_repo.set_team_mode(parent_id, True)
            await container.team.update_settings(members=[], max_parallel=1)
            launches = []

            class FakeDsh:
                async def start_run(self, instruction, **kwargs):
                    launches.append({"instruction": instruction, **kwargs})
                    run_id = kwargs["run_id"]
                    return SimpleNamespace(
                        pid=1,
                        pgid=None,
                        to_dict=lambda: {"run_id": run_id, "status": "running"},
                    )

            service = container.task_run_service
            service._runtime = lambda runtime_id: DshRuntime(  # noqa: SLF001
                FakeDsh(), workspace=str(tmp_path)
            )

            async def no_monitor(*_args, **_kwargs):
                return None

            container.team._monitor = no_monitor  # noqa: SLF001
            scheduled = []
            create_task = asyncio.create_task

            def track_task(coro):
                task = create_task(coro)
                scheduled.append(task)
                return task

            original_create_task = asyncio.create_task
            asyncio.create_task = track_task
            try:
                job = await container.team.spawn(
                    container=container,
                    parent_task=parent,
                    subtasks=[{"title": "执行", "instruction": "验证 DSH 启动"}],
                )
                await asyncio.gather(*scheduled)
            finally:
                asyncio.create_task = original_create_task

            assert len(launches) == 1
            launch = launches[0]
            child_id = uuid.UUID(job.members[0]["task_id"])
            child = await container.task_repo.get(child_id)
            assert child.agent_id is None
            assert child.run_id == launch["run_id"]
            assert launch["task_id"] == str(child_id)
            assert launch["model"] == OFFER["model"]
            assert launch["channel"].base_url.startswith("http://127.0.0.1:")
            turn = await container.task_repo.latest_accepted(child_id)
            assert turn is not None
            assert turn.client_message_id == f"team:{child_id}"
            assert turn.run_id == child.run_id
            assert container.commerce_grants.read(turn)
            assert container.commerce_runs.get(child.run_id) is not None

            await container.task_repo.set_status(child_id, TaskStatus.COMPLETED)
            await container._on_run_terminal(  # noqa: SLF001
                "dsh.run_completed", {"run_id": child.run_id}
            )
            assert container.commerce_runs.get(child.run_id) is None

        asyncio.run(_check())


# --- 受限通道 ---


def test_restricted_channel_carries_no_secrets(tmp_path: Path) -> None:
    """`ModelChannel` 序列化结果不含任何密钥 / 授权原文（§8.1 第 2 条）。"""
    key = DeviceKey(device_id="device_demo", key_id="k1", secret=b"secret-material" * 2 + b"!!")
    binding = AdapterBinding(
        base_url="http://127.0.0.1:45123/v1",
        api_key="ephemeral-token-value",
        wire_api="chat",
    )
    channel = build_restricted_channel(binding)
    assert_channel_is_restricted(channel)

    serialized = json.dumps(asdict(channel), ensure_ascii=False, default=str)
    # 只带本轮回环地址与临时认证；长期身份与授权引用都不在
    assert binding.api_key in serialized
    assert channel.key_id == ""
    assert channel.account_identity == ""
    assert channel.account_home is None
    for forbidden in (
        "grant_continue_demo",
        "grant_mock",
        "secret-material",
        key.secret.hex(),
        "authorization_ref",
        "device_private",
    ):
        assert forbidden not in serialized

    # 签名头是给云端用的，不进入通道对象
    headers = sign_headers(
        key,
        method="POST",
        url="https://cloud.flux.test/api/devices/device_demo/commerce/runs",
        authorization_ref="g",
        logical_request_id="req_demo_01",
    )
    assert headers["Signature"] not in serialized
    assert headers["Signature-Input"] not in serialized
    assert headers["Content-Digest"] not in serialized


def test_channel_guard_rejects_non_loopback_and_identity() -> None:
    """内置通道必须指向回环地址且不带长期身份，否则启动前就拒绝。"""
    from flux.errors import ConfigurationError

    remote = build_restricted_channel(
        AdapterBinding(base_url="https://api.example.com/v1", api_key="temporary")
    )
    with pytest.raises(ConfigurationError):
        assert_channel_is_restricted(remote)

    leaked = build_restricted_channel(
        AdapterBinding(base_url="http://127.0.0.1:1/v1", api_key="temporary")
    )
    leaked.key_id = "key_live_123"
    with pytest.raises(ConfigurationError):
        assert_channel_is_restricted(leaked)


# --- 来源解析单元测试 ---


def test_resolve_source_rejects_mixed_arguments() -> None:
    """来源解析在服务层就拒绝混用，不依赖 API 边界的 pydantic 校验。"""
    from flux.errors import AIOSError

    with pytest.raises(AIOSError) as flux_key:
        selection_module.resolve_source(
            selection_module.SelectionInput(
                model_source="flux",
                model="demo-code",
                key_id="550e8400-e29b-41d4-a716-446655440000",
                offer_id="offer_demo",
                price_version="pv_1",
            )
        )
    assert flux_key.value.code == "source_conflict"

    with pytest.raises(AIOSError) as byok_offer:
        selection_module.resolve_source(
            selection_module.SelectionInput(
                model_source="byok",
                model="demo-code",
                key_id="550e8400-e29b-41d4-a716-446655440000",
                offer_id="offer_demo",
            )
        )
    assert byok_offer.value.code == "source_conflict"

    assert (
        selection_module.resolve_source(selection_module.SelectionInput(model="demo-code"))
        is ModelSource.NATIVE
    )
    assert (
        selection_module.resolve_source(
            selection_module.SelectionInput(
                model_source="flux",
                model="demo-code",
                offer_id="offer_demo",
                price_version="pv_1",
            )
        )
        is ModelSource.FLUX
    )


def test_legacy_task_never_resolves_to_flux() -> None:
    """历史任务（无来源字段）按 key 推导，绝不返回 flux。"""

    class _Task:
        def __init__(self, api_key_id: object) -> None:
            self.model_source = None
            self.api_key_id = api_key_id

    assert selection_module.legacy_source_of(_Task(None)) is ModelSource.NATIVE
    assert selection_module.legacy_source_of(_Task(uuid.uuid4())) is ModelSource.BYOK
    assert selection_module.legacy_source_of(_Task(None)) is not ModelSource.FLUX


def test_selection_state_projection_is_ready_for_legacy() -> None:
    """历史任务没有 selection_state 时视为 ready（按原契约可用）。"""

    class _Task:
        model_source = None
        api_key_id = None
        selection_state = None

    assert selection_module.selection_state_of(_Task()) is SelectionState.READY


# --- 付费 Run 的完整通路（模拟云端） ---


def test_paid_run_opens_restricted_adapter_and_relays(tmp_path: Path) -> None:
    """内置 Run：兑换授权 → 打开本机入口 → 推理事件流回到调用方。"""
    settings = _commerce_settings(tmp_path)
    service = CommerceService(settings)

    async def _run() -> tuple[str, dict[str, str]]:
        key = service.device_key()
        scope = AdapterScope(
            run_id="run_paid_1",
            task_id="task_paid_1",
            turn_id="turn_paid_1",
            client_message_id="msg_paid_1",
            model="demo-code",
            wire_api="chat",
            permission_mode="normal",
            offer_id="offer_demo",
            price_version="pv_1",
            selection_revision=1,
            content_commitment="abc",
        )
        from flux.core.commerce.local_adapter import LocalModelAdapter

        adapter = LocalModelAdapter(
            client=service.client,
            device_key=key,
            scope=scope,
            authorization_ref="auth_demo",
        )
        binding = await adapter.open()
        try:
            import httpx

            async with httpx.AsyncClient(trust_env=False) as http:
                response = await http.post(
                    f"{binding.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {binding.api_key}"},
                    json={
                        "model": "demo-code",
                        "messages": [{"role": "user", "content": "只读查看项目说明"}],
                        "stream": False,
                    },
                )
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["choices"][0]["message"]["content"].startswith("[flux-mock]")
            return binding.base_url, {"token": binding.api_key}
        finally:
            await adapter.close()

    base_url, auth = asyncio.run(_run())
    assert base_url.startswith("http://127.0.0.1:")
    assert auth["token"]


def test_adapter_rejects_wrong_token_and_paths(tmp_path: Path) -> None:
    """本机入口只接受本轮临时认证与白名单路径。"""
    settings = _commerce_settings(tmp_path)
    service = CommerceService(settings)
    from flux.core.commerce.local_adapter import LocalModelAdapter

    scope = AdapterScope(
        run_id="run_guard",
        task_id="task_guard",
        turn_id="turn_guard",
        client_message_id="msg_guard",
        model="demo-code",
        wire_api="chat",
        permission_mode="normal",
        offer_id="offer_demo",
        price_version="pv_1",
        selection_revision=1,
        content_commitment="abc",
    )

    async def _run() -> tuple[int, int]:
        adapter = LocalModelAdapter(
            client=service.client,
            device_key=service.device_key(),
            scope=scope,
            authorization_ref="auth_guard",
        )
        binding = await adapter.open()
        try:
            import httpx

            async with httpx.AsyncClient(trust_env=False) as http:
                bad_token = await http.post(
                    f"{binding.base_url}/chat/completions",
                    headers={"Authorization": "Bearer wrong"},
                    json={"messages": [{"role": "user", "content": "x"}]},
                )
                bad_path = await http.post(
                    f"{binding.base_url}/unknown",
                    headers={"Authorization": f"Bearer {binding.api_key}"},
                    json={},
                )
            return bad_token.status_code, bad_path.status_code
        finally:
            await adapter.close()

    assert asyncio.run(_run()) == (401, 404)


def test_closed_adapter_rejects_further_requests(tmp_path: Path) -> None:
    """关闭入口后拒绝新请求：Run 结束 / 取消 / 启动失败都要收口（§8.1 第 6 条）。"""
    settings = _commerce_settings(tmp_path)
    service = CommerceService(settings)
    from flux.core.commerce.local_adapter import LocalModelAdapter

    scope = AdapterScope(
        run_id="run_closed",
        task_id="task_closed",
        turn_id="turn_closed",
        client_message_id="msg_closed",
        model="demo-code",
        wire_api="chat",
        permission_mode="normal",
        offer_id="offer_demo",
        price_version="pv_1",
        selection_revision=1,
        content_commitment="abc",
    )

    async def _run() -> int:
        adapter = LocalModelAdapter(
            client=service.client,
            device_key=service.device_key(),
            scope=scope,
            authorization_ref="auth_closed",
        )
        binding = await adapter.open()
        await adapter.close()
        import httpx

        async with httpx.AsyncClient(trust_env=False) as http:
            # 端口已释放：连接被拒，等价于入口关闭
            with pytest.raises(httpx.ConnectError):
                await http.post(
                    f"{binding.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {binding.api_key}"},
                    json={"messages": [{"role": "user", "content": "x"}]},
                )
        return 0

    assert asyncio.run(_run()) == 0
    assert asyncio.run(service.aclose()) is None


# --- 付费 Run 启动路径（不依赖真实 SDK） ---


def test_paid_run_start_uses_restricted_channel_and_closes_on_terminal(tmp_path: Path) -> None:
    """内置 Run：按来源显式分支 → 受限通道 → Run 终态关闭入口（§8.1）。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        task = _flux_task(client, "付费启动")
        task_id = uuid.UUID(task["id"])
        container = client.app.state.container

        async def _run() -> None:
            from flux.core.agent_runtime.runtimes.base import RuntimeLaunch, RuntimeProcess

            launched: list[RuntimeLaunch] = []

            class _Runtime:
                async def prepare(self, *, task, agent, run_id, instruction, channel=None):
                    launched.append(channel)
                    return RuntimeLaunch(
                        runtime_id="opencode",
                        run_id=run_id,
                        instruction=instruction,
                        model=task.model or "",
                        task_id=str(task.id),
                        channel=channel,
                    )

                async def start(self, launch):
                    return RuntimeProcess(
                        runtime_id="opencode",
                        run_id=launch.run_id,
                        pid=1,
                        snapshot={"run_id": launch.run_id, "status": "running"},
                    )

            service = container.task_run_service
            original_runtime = service._runtime  # noqa: SLF001
            original_ready = service.require_ready
            service._runtime = lambda runtime_id: _Runtime()  # noqa: SLF001

            async def _ready(runtime_id: str) -> None:  # noqa: ANN202
                return None

            service.require_ready = _ready  # type: ignore[method-assign]
            try:
                fresh = await container.task_repo.get(task_id)
                await container.task_repo.set_status(task_id, TaskStatus.CANCELLED)
                # 先受理一条带授权的轮次，再让服务按内置来源启动
                acceptance = await container.turn_repo.accept(
                    TurnRequest(
                        account_scope="local",
                        device_id="device_demo",
                        client_message_id=str(uuid.uuid4()),
                        task_id=task_id,
                        content="继续",
                        model_source=ModelSource.FLUX,
                        model="demo-code",
                        offer_id="offer_demo",
                        price_version="pv_1",
                        selection_revision=1,
                        grant_id="grant_live_demo",
                        start=True,
                    )
                )
                await container.commerce_grants.attach(acceptance.turn, "grant_live_demo")
                async with container.session_factory() as session:  # type: ignore[attr-defined]
                    row = await session.get(type(acceptance.turn), acceptance.turn.id)
                    row.grant_ref = container.commerce_grants.seal("grant_live_demo")
                    await session.commit()

                fresh = await container.task_repo.get(task_id)
                result = await service.start(fresh)
                channel = launched[0]
                # 通道只指向本机适配器，且不带长期身份
                assert channel is not None
                assert channel.base_url.startswith("http://127.0.0.1:")
                assert channel.key_id == ""
                assert channel.account_identity == ""
                serialized = json.dumps(asdict(channel), ensure_ascii=False, default=str)
                assert "grant_live_demo" not in serialized
                assert result.run["run_id"]

                # Run 终态：适配器入口关闭、轮次收敛
                paid = container.commerce_runs.get(result.run["run_id"])
                assert paid is not None
                await container.task_repo.set_status(task_id, TaskStatus.COMPLETED)
                await container._on_run_terminal(
                    "dsh.run_completed", {"run_id": result.run["run_id"]}
                )  # noqa: SLF001
                assert container.commerce_runs.get(result.run["run_id"]) is None
                turn = await container.task_repo.latest_turn(task_id)
                assert turn is not None and turn.state == "completed"
            finally:
                service._runtime = original_runtime  # noqa: SLF001
                service.require_ready = original_ready  # type: ignore[method-assign]

        asyncio.run(_run())


def test_paid_start_without_turn_is_rejected(tmp_path: Path) -> None:
    """没有已受理轮次的内置任务不能启动：绝不凭空兑换授权。"""
    settings = _commerce_settings(tmp_path)
    with _client(settings) as client:
        task = _flux_task(client, "无轮次")
        container = client.app.state.container

        async def _run() -> None:
            fresh = await container.task_repo.get(uuid.UUID(task["id"]))
            with pytest.raises(Exception) as error:
                await container.task_run_service._paid_channel(  # noqa: SLF001
                    task=fresh, run_id="run_no_turn", runtime_id="opencode"
                )
            assert getattr(error.value, "code", "") == "upgrade_required"

        asyncio.run(_run())


def test_send_paid_first_or_start_draft_once(tmp_path: Path) -> None:
    from flux.core.agent_runtime.runtimes.service import RunStartResult

    with _client(_commerce_settings(tmp_path)) as client:
        container = client.app.state.container
        starts = []

        async def start(task, *args):
            turn = await container.task_repo.latest_accepted(task.id)
            assert container.commerce_grants.read(turn) == "grant_once"
            starts.append(task.id)
            return RunStartResult(task=task, run={"run_id": "fake"})

        container.task_run_service.start = start
        draft = _flux_task(client, "草稿")
        body = {**OFFER, "agent_id": draft["agent_id"], "description": "直接发送", "start": True}
        assert client.post(f"{PREFIX}/tasks", json=body).json()["code"] == "grant_denied"
        body.update(grant_id="grant_once", client_message_id=str(uuid.uuid4()))
        assert client.post(f"{PREFIX}/tasks", json={**body, "start": False}).status_code == 400
        for _ in range(2):
            result = client.post(f"{PREFIX}/tasks", json=body)
            assert result.status_code == 200, result.text
        url = f"{PREFIX}/tasks/{draft['id']}/start"
        result = client.post(url, json={"grant_id": "grant_once"})
        assert result.status_code == 200, result.text
        assert client.post(url, json={"grant_id": "grant_other"}).status_code == 409
        assert len(starts) == 2


def test_continue_same_text_without_request_id_is_a_new_turn(tmp_path: Path) -> None:
    from flux.core.agent_runtime.runtimes.service import RunStartResult

    with _client(_commerce_settings(tmp_path)) as client:
        container = client.app.state.container
        starts = []

        async def start(task, *args, **kwargs):
            starts.append(task.id)
            return RunStartResult(task=task, run={"run_id": "fake"})

        container.task_run_service.start = start
        task_id = _terminal_flux_task(client, "首条")
        for index in range(2):
            asyncio.run(container.task_repo.set_status(uuid.UUID(task_id), TaskStatus.CANCELLED))
            result = client.post(
                f"{PREFIX}/tasks/{task_id}/continue",
                json={
                    "content": "继续",
                    "model_source": "flux",
                    "selection_revision": 1,
                    "grant_id": f"grant_{index}",
                },
            )
            assert result.status_code == 200, result.text
        assert len(starts) == 2


def test_preview_catalog_is_scoped(tmp_path: Path) -> None:
    with _client(_commerce_settings(tmp_path)) as client:
        url = f"{PREFIX}/commerce/catalog"
        assert not client.get(url + "?runtime=codex").json()["data"]["items"]
        assert not client.get(url + "?runtime=opencode&mode=full").json()["data"]["items"]
        data = client.get(url + "?runtime=opencode").json()["data"]
        assert data["mock"] and data["items"][0]["model_id"] == "demo-code"


def test_round_trip_between_keys_gateway_and_native(tmp_path: Path) -> None:
    with _client(_commerce_settings(tmp_path)) as client:
        task = _flux_task(client, "来源往返")
        url = f"{PREFIX}/tasks/{task['id']}/model"
        first, second = _create_key(client), _create_key(client)
        for rev, choice in enumerate(
            [
                {"model": "deepseek-v4-pro", "key_id": first["id"]},
                {"model": "deepseek-v4-pro", "key_id": second["id"]},
                OFFER,
                {"model": ""},
            ],
            1,
        ):
            result = client.post(url, json={**choice, "expected_selection_revision": rev})
            assert result.status_code == 200, result.text
            row = result.json()["data"]
            assert row["selection_revision"] == rev + 1
            assert row["model_source"] == (
                "byok" if "key_id" in choice else choice.get("model_source", "native")
            )
            assert row.get("api_key_id") == choice.get("key_id")
            assert row.get("offer_id") == choice.get("offer_id")
            assert row.get("price_version") == choice.get("price_version")


def test_switch_checks_saved_task_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from flux.core.commerce.service import CommerceService

    with _client(_commerce_settings(tmp_path)) as client:
        task = _flux_task(client, "权限模式")
        url = f"{PREFIX}/tasks/{task['id']}"
        native = client.post(url + "/model", json={"model": "", "expected_selection_revision": 1})
        assert native.status_code == 200, native.text
        plan = client.post(url + "/permission-mode", json={"mode": "plan"})
        assert plan.status_code == 200, plan.text
        seen = []

        async def catalogue(self, runtime, mode):
            seen.append(mode)
            return []

        monkeypatch.setattr(CommerceService, "offers", catalogue)
        result = client.post(url + "/model", json={**OFFER, "expected_selection_revision": 2})
        assert seen == ["plan"]
        assert result.json()["code"] == "unsupported_route"
        saved = client.get(url).json()["data"]
        assert saved["model_source"] == "native"
        assert saved["selection_revision"] == 2
