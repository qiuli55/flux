"""密钥库 API 测试：加密落库、掩码响应、CRUD 与任务级 key 引用。"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from collections.abc import Callable

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime.runtimes.base import ModelChannel
from flux.core.key_vault.probe import probe_channel

PREFIX = "/api/v1"


def _create_key(client: TestClient, **overrides: object) -> dict:
    body = {
        "name": "DeepSeek 官方",
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com",
        "api_key": "sk-test-12345678",
        "models": ["deepseek-v4-pro"],
    }
    body.update(overrides)
    response = client.post(f"{PREFIX}/keys", json=body)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _db_path(settings: Settings) -> str:
    return settings.database_url.split("///", 1)[-1]


def test_create_and_list_never_returns_the_secret(client: TestClient, settings: Settings) -> None:
    created = _create_key(client)
    assert created["key_hint"] == "••••5678"
    assert "api_key" not in created
    assert "key_ciphertext" not in created

    listed = client.get(f"{PREFIX}/keys").json()["data"]
    assert len(listed) == 1
    assert listed[0]["id"] == created["id"]
    assert "api_key" not in listed[0]
    assert "key_ciphertext" not in listed[0]

    # 直接查库：密文里不能出现明文 key
    with sqlite3.connect(_db_path(settings)) as conn:
        row = conn.execute("SELECT key_ciphertext FROM api_keys").fetchone()
    assert row is not None
    assert b"sk-test-12345678" not in bytes(row[0])


def test_duplicate_name_conflicts(client: TestClient) -> None:
    _create_key(client)
    response = client.post(
        f"{PREFIX}/keys",
        json={
            "name": "DeepSeek 官方",
            "provider": "deepseek",
            "api_key": "sk-another-9999",
            "models": ["deepseek-chat"],
        },
    )
    assert response.status_code == 409, response.text


def test_invalid_provider_and_missing_base_url_are_rejected(client: TestClient) -> None:
    bad = client.post(
        f"{PREFIX}/keys",
        json={"name": "x", "provider": "nope", "api_key": "sk-x", "models": ["m"]},
    )
    assert bad.status_code == 422

    missing = client.post(
        f"{PREFIX}/keys",
        json={
            "name": "y",
            "provider": "openai_compatible",
            "api_key": "sk-x",
            "models": ["m"],
        },
    )
    assert missing.status_code == 400, missing.text


def test_partial_update_keeps_the_key_when_blank(client: TestClient) -> None:
    created = _create_key(client)
    response = client.patch(
        f"{PREFIX}/keys/{created['id']}",
        json={"name": "DeepSeek 备用", "enabled": False, "api_key": "  "},
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["name"] == "DeepSeek 备用"
    assert updated["enabled"] is False
    assert updated["key_hint"] == created["key_hint"]


def test_task_model_can_reference_a_key_and_delete_marks_source_removed(
    client: TestClient,
) -> None:
    key = _create_key(client)
    created = client.post(
        f"{PREFIX}/tasks",
        json={
            "description": "用 key 库模型跑一次",
            "model": "deepseek-v4-pro",
            "key_id": key["id"],
        },
    )
    assert created.status_code == 200, created.text
    task = created.json()["data"]
    assert task["model"] == "deepseek-v4-pro"
    assert task["api_key_id"] == key["id"]
    assert task["source_removed"] is False

    deleted = client.delete(f"{PREFIX}/keys/{key['id']}")
    assert deleted.status_code == 200, deleted.text
    reloaded = client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]
    # 不静默回落默认模型：保留原模型 id，只标记来源已移除、清空外键。
    assert reloaded["model"] == "deepseek-v4-pro"
    assert reloaded["api_key_id"] is None
    assert reloaded["source_removed"] is True
    assert reloaded["removed_source_id"] == f"key:{key['id']}"

    # 没有重新选择来源就启动 Run：统一 422 source_removed，绝不改用默认模型或其它密钥。
    started = client.post(f"{PREFIX}/tasks/{task['id']}/start", json={})
    assert started.status_code == 422, started.text
    assert started.json()["code"] == "source_removed"
    assert started.json()["data"]["source_id"] == f"key:{key['id']}"
    assert "来源已被移除" in started.json()["message"]

    # 重新选择模型后清除「来源已移除」，可以再次启动。
    reselected = client.post(
        f"{PREFIX}/tasks/{task['id']}/model",
        json={"model": "deepseek-v4-flash"},
    )
    assert reselected.status_code == 200, reselected.text
    assert reselected.json()["data"]["source_removed"] is False
    assert reselected.json()["data"]["removed_source_id"] is None


def test_key_models_are_exposed_per_runtime(client: TestClient) -> None:
    deepseek = _create_key(client)
    openai = _create_key(
        client,
        name="OpenAI 官方",
        provider="openai",
        base_url="https://api.openai.com/v1",
        api_key="sk-openai-abcdef12",
        models=["gpt-5.5"],
    )
    codex = client.post(
        f"{PREFIX}/agents",
        json={"name": "codex-agent", "role": "developer", "runtime": "codex"},
    )
    assert codex.status_code == 200, codex.text
    dsh = client.post(
        f"{PREFIX}/agents",
        json={"name": "dsh-agent", "role": "developer", "runtime": "dsh"},
    )
    assert dsh.status_code == 200, dsh.text

    agents = {a["spec"]["name"]: a for a in client.get(f"{PREFIX}/agents").json()["data"]}
    builtin_models = {(m["key_id"], m["model"]) for m in agents["dsh-agent"]["spec"]["key_models"]}
    codex_models = {(m["key_id"], m["model"]) for m in agents["codex-agent"]["spec"]["key_models"]}
    # 87621c57 起 dsh 的模型通道走 OpenAI 兼容协议（DEEPSEEK_BASE_URL / base_url + api_key），
    # 所以 OpenAI 官方 key 也对该 Agent 可见；协议层仍不兼容的（如 Anthropic）不出现。
    assert (deepseek["id"], "deepseek-v4-pro") in builtin_models
    assert (openai["id"], "gpt-5.5") in builtin_models
    assert (deepseek["id"], "deepseek-v4-pro") in codex_models
    assert (openai["id"], "gpt-5.5") in codex_models
    # AC-only 的 Anthropic key 两个 runtime 都不能用
    anthropic = _create_key(
        client,
        name="Anthropic 官方",
        provider="anthropic",
        base_url="",
        anthropic_base_url="https://api.anthropic.com",
        api_key="sk-ant-abcdef12",
        models=["claude-sonnet-4-5"],
    )
    agents = {a["spec"]["name"]: a for a in client.get(f"{PREFIX}/agents").json()["data"]}
    for name in ("dsh-agent", "codex-agent"):
        models = {(m["key_id"], m["model"]) for m in agents[name]["spec"]["key_models"]}
        assert (anthropic["id"], "claude-sonnet-4-5") not in models, name


# --- 连通性探测（保存后校验端点/模型是否可用）---


def _probe_channel_stub(provider: str = "deepseek") -> ModelChannel:
    return ModelChannel(
        provider=provider,
        base_url="https://api.deepseek.com",
        api_key="sk-test-12345678",
        key_id="stub-key",
    )


async def _run_probe(
    handler: Callable[[httpx.Request], httpx.Response], provider: str = "deepseek"
) -> dict[str, object]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await probe_channel(_probe_channel_stub(provider), "deepseek-v4-pro", client=client)


async def test_probe_channel_ok_hits_chat_completions() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"choices": [{"message": {"content": "可用"}}]})

    result = await _run_probe(handler)

    assert result["ok"] is True
    assert result["error_code"] == ""
    assert result["reply"] == "可用"
    assert result["latency_ms"] >= 0
    assert seen["url"] == "https://api.deepseek.com/chat/completions"
    assert seen["auth"] == "Bearer sk-test-12345678"


async def test_probe_channel_maps_auth_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid api key"}})

    result = await _run_probe(handler)

    assert result["ok"] is False
    assert result["error_code"] == "provider_auth_error"
    assert "鉴权失败" in str(result["error"])


async def test_probe_channel_maps_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("connect timeout", request=request)

    result = await _run_probe(handler)

    assert result["ok"] is False
    assert result["error_code"] == "provider_timeout"


def test_probe_endpoint_uses_vault_key(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    created = _create_key(client)
    calls: dict[str, object] = {}

    async def fake_probe(vault: object, key_id: str) -> dict[str, object]:
        calls["key_id"] = key_id
        return {"ok": True, "skipped": False, "latency_ms": 12, "error": ""}

    monkeypatch.setattr("flux.api.v1.keys.probe_vault_key", fake_probe)

    response = client.post(f"{PREFIX}/keys/{created['id']}/probe")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["ok"] is True
    assert data["latency_ms"] == 12
    assert calls["key_id"] == created["id"]


def test_probe_persists_last_probe_and_edit_invalidates_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create_key(client)

    async def fake_probe(vault: object, key_id: str) -> dict[str, object]:
        return {
            "ok": True,
            "skipped": False,
            "model": "deepseek-v4-pro",
            "latency_ms": 1180,
            "error_code": "",
        }

    monkeypatch.setattr("flux.api.v1.keys.probe_vault_key", fake_probe)

    response = client.post(f"{PREFIX}/keys/{created['id']}/probe")
    assert response.status_code == 200, response.text

    # 服务端持久化：同一进程内再次读取仍在（不是只放在本机内存）。
    listed = client.get(f"{PREFIX}/keys").json()["data"][0]
    probe = listed["last_probe"]
    assert probe["ok"] is True
    assert probe["error_code"] is None
    assert probe["latency_ms"] == 1180
    assert probe["model"] == "deepseek-v4-pro"
    assert probe["checked_at"]

    # 修改会影响连通性的字段 → 旧结论作废、配置版本递增，目录显示「未检查」。
    updated = client.patch(
        f"{PREFIX}/keys/{created['id']}",
        json={"models": ["deepseek-v4-pro", "deepseek-chat"]},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["last_probe"] is None
    assert updated.json()["data"]["probe_generation"] == 1
    assert client.get(f"{PREFIX}/keys").json()["data"][0]["last_probe"] is None


def test_disabled_key_probe_does_not_overwrite_last_probe(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create_key(client)
    state = {"disabled": False}

    async def fake_probe(vault: object, key_id: str) -> dict[str, object]:
        if state["disabled"]:
            return {"ok": False, "skipped": True, "error_code": "key_disabled"}
        return {"ok": True, "skipped": False, "model": "deepseek-v4-pro", "latency_ms": 1}

    monkeypatch.setattr("flux.api.v1.keys.probe_vault_key", fake_probe)
    assert client.post(f"{PREFIX}/keys/{created['id']}/probe").status_code == 200

    # 停用后探测返回 skipped：不把 skipped 写成通过，也不清除已有结论。
    client.patch(f"{PREFIX}/keys/{created['id']}", json={"enabled": False})
    state["disabled"] = True
    skipped = client.post(f"{PREFIX}/keys/{created['id']}/probe")
    assert skipped.status_code == 200
    assert skipped.json()["data"]["skipped"] is True
    listed = client.get(f"{PREFIX}/keys").json()["data"][0]
    assert listed["last_probe"]["ok"] is True


def test_probe_disabled_key_is_skipped(client: TestClient) -> None:
    created = _create_key(client, enabled=False)

    response = client.post(f"{PREFIX}/keys/{created['id']}/probe")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["ok"] is False
    assert data["skipped"] is True
    assert data["error_code"] == "key_disabled"


def test_switch_model_with_key_and_agent_switch_clears_it(client: TestClient) -> None:
    key = _create_key(client)
    task = client.post(f"{PREFIX}/tasks", json={"description": "切模型", "agent_id": None}).json()[
        "data"
    ]
    agent_id = client.post(
        f"{PREFIX}/agents",
        json={"name": "builtin-2", "role": "developer", "runtime": "dsh"},
    ).json()["data"]["id"]

    switched = client.post(
        f"{PREFIX}/tasks/{task['id']}/model",
        json={"model": "deepseek-v4-pro", "key_id": key["id"]},
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["data"]["api_key_id"] == key["id"]

    moved = client.post(f"{PREFIX}/tasks/{task['id']}/agent", json={"agent_id": agent_id})
    assert moved.status_code == 200, moved.text
    assert moved.json()["data"]["model"] is None
    assert moved.json()["data"]["api_key_id"] is None


def test_switch_agent_and_model_on_a_finished_task(client: TestClient) -> None:
    """终态对话也能换 Agent / 模型：切换只影响下一次续聊，不执行任何东西。"""
    task = client.post(f"{PREFIX}/tasks", json={"description": "终态切换"}).json()["data"]
    assert client.post(f"{PREFIX}/tasks/{task['id']}/cancel").status_code == 200
    key = _create_key(client)
    agent_id = client.post(
        f"{PREFIX}/agents",
        json={"name": "builtin-3", "role": "developer", "runtime": "dsh"},
    ).json()["data"]["id"]

    switched = client.post(
        f"{PREFIX}/tasks/{task['id']}/model",
        json={"model": "deepseek-v4-pro", "key_id": key["id"]},
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["data"]["api_key_id"] == key["id"]

    moved = client.post(f"{PREFIX}/tasks/{task['id']}/agent", json={"agent_id": agent_id})
    assert moved.status_code == 200, moved.text
    assert moved.json()["data"]["agent_id"] == agent_id


# --- 探测配置版本（B）：竞态丢弃 / name、enabled 不递增 ---


def test_name_and_enabled_do_not_bump_probe_generation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create_key(client)
    assert created["probe_generation"] == 0

    renamed = client.patch(f"{PREFIX}/keys/{created['id']}", json={"name": "改名"})
    assert renamed.status_code == 200
    assert renamed.json()["data"]["probe_generation"] == 0

    disabled = client.patch(f"{PREFIX}/keys/{created['id']}", json={"enabled": False})
    assert disabled.status_code == 200
    assert disabled.json()["data"]["probe_generation"] == 0

    # 影响连通性的字段才递增版本。
    changed = client.patch(
        f"{PREFIX}/keys/{created['id']}",
        json={"api_key": "sk-another-9999"},
    )
    assert changed.status_code == 200
    assert changed.json()["data"]["probe_generation"] == 1


def test_probe_result_is_discarded_when_config_changes_while_probing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    created = _create_key(client)
    probe_started = threading.Event()
    release_probe = threading.Event()

    async def fake_probe(vault: object, key_id: str) -> dict[str, object]:
        probe_started.set()
        # 让出事件循环，等待测试线程并发 PATCH 修改 models。
        await asyncio.to_thread(release_probe.wait, 10)
        return {"ok": True, "skipped": False, "model": "deepseek-v4-pro", "latency_ms": 5}

    monkeypatch.setattr("flux.api.v1.keys.probe_vault_key", fake_probe)

    box: dict[str, object] = {}

    def run_probe() -> None:
        box["response"] = client.post(f"{PREFIX}/keys/{created['id']}/probe")

    worker = threading.Thread(target=run_probe)
    worker.start()
    assert probe_started.wait(10), "探测没有开始"
    patched = client.patch(
        f"{PREFIX}/keys/{created['id']}",
        json={"models": ["deepseek-v4-pro", "deepseek-chat"]},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["data"]["probe_generation"] == 1
    release_probe.set()
    worker.join(20)
    assert not worker.is_alive()

    response = box["response"]
    assert response.status_code == 200, response.text
    assert response.json()["data"]["discarded"] is True
    listed = client.get(f"{PREFIX}/keys").json()["data"][0]
    assert listed["last_probe"] is None


def test_probe_after_key_deleted_does_not_write_or_raise(client: TestClient) -> None:
    created = _create_key(client)
    vault = client.app.state.container.key_vault  # type: ignore[attr-defined]
    assert client.delete(f"{PREFIX}/keys/{created['id']}").status_code == 200

    async def run() -> object:
        return await vault.record_probe(
            created["id"],
            {"ok": True, "skipped": False, "model": "m", "latency_ms": 1},
            expected_generation=0,
        )

    assert asyncio.run(run()) is False


def test_dual_endpoints_at_least_one_and_runtime_routing(client: TestClient) -> None:
    """兼容端点支持 OpenAI 格式与 AC 格式：不必都填，但至少填一个；按 Agent 协议自动路由。"""
    from flux.core.agent_runtime.model_catalog import (
        KeyEntry,
        supports_key,
        vault_models_for_runtime,
    )

    # 1) 两个都不填 → 拒绝
    empty_resp = client.post(
        f"{PREFIX}/keys",
        json={
            "name": "空端点兼容",
            "provider": "openai_compatible",
            "base_url": "",
            "anthropic_base_url": "",
            "api_key": "sk-dual-11112222",
            "models": ["claude-sonnet-4-5"],
        },
    )
    assert empty_resp.status_code == 400
    assert "至少填写一个" in empty_resp.text

    # 2) 只填 AC 格式端点 → 允许；Claude Code / OpenCode 可用，Codex 不可用
    ac_only = _create_key(
        client,
        name="仅 AC 中转",
        provider="openai_compatible",
        base_url="",
        anthropic_base_url="https://ac.example.com",
        models=["claude-sonnet-4-5"],
    )
    assert ac_only["base_url"] == ""
    assert ac_only["anthropic_base_url"] == "https://ac.example.com"
    assert supports_key(
        "claude-code", "openai_compatible", base_url="", anthropic_base_url="https://ac.example.com"
    )
    assert supports_key(
        "opencode", "openai_compatible", base_url="", anthropic_base_url="https://ac.example.com"
    )
    assert not supports_key(
        "codex", "openai_compatible", base_url="", anthropic_base_url="https://ac.example.com"
    )

    # 3) 同时填 OpenAI 与 AC 端点 → Codex 与 Claude Code 都可用
    dual = _create_key(
        client,
        name="双协议中转",
        provider="openai_compatible",
        base_url="https://openai.example.com/v1",
        anthropic_base_url="https://ac.example.com",
        models=["claude-sonnet-4-5", "gpt-5"],
    )
    assert dual["base_url"] == "https://openai.example.com/v1"
    assert dual["anthropic_base_url"] == "https://ac.example.com"
    entry = KeyEntry(
        id=dual["id"],
        name=dual["name"],
        provider=dual["provider"],
        base_url=dual["base_url"],
        anthropic_base_url=dual["anthropic_base_url"],
        wire_api="",
        models=tuple(dual["models"]),
        key_hint=dual["key_hint"],
        enabled=True,
    )
    assert len(vault_models_for_runtime([entry], "codex")) == 2
    assert len(vault_models_for_runtime([entry], "claude-code")) == 2


def test_acp_model_catalog_and_switch_back_to_native(client: TestClient) -> None:
    google = _create_key(
        client, name="AI Studio", provider="gemini", base_url="", models=["gemini-example"]
    )
    openai = _create_key(
        client, name="API gateway", provider="openai", base_url="", models=["gpt-example"]
    )
    agent_ids = {
        name: client.post(
            f"{PREFIX}/agents",
            json={"name": name, "role": "developer", "runtime": name},
        ).json()["data"]["id"]
        for name in ("antigravity", "copilot", "cursor", "kiro", "gemini", "opencode")
    }
    agents = {a["spec"]["name"]: a["spec"] for a in client.get(f"{PREFIX}/agents").json()["data"]}
    choices = {
        name: {item["key_id"] for item in agent["key_models"]} for name, agent in agents.items()
    }
    assert choices["antigravity"] == {google["id"]}
    assert choices["copilot"] == {openai["id"]}
    assert choices["cursor"] == {openai["id"]}
    assert choices["gemini"] == {google["id"]}
    assert not choices["kiro"]
    assert google["id"] not in choices["opencode"]

    task = client.post(
        f"{PREFIX}/tasks",
        json={
            "description": "Review the sample",
            "agent_id": agent_ids["antigravity"],
            "permission_mode": "plan",
        },
    )
    assert task.status_code == 200, task.text
    task_id = task.json()["data"]["id"]
    path = f"{PREFIX}/tasks/{task_id}/model"
    wrong = client.post(path, json={"model": "gpt-example", "key_id": openai["id"]})
    assert wrong.status_code == 400
    chosen = client.post(path, json={"model": "gemini-example", "key_id": google["id"]})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["data"]["api_key_id"] == google["id"]
    reset = client.post(path, json={"model": ""})
    assert reset.status_code == 200, reset.text
    assert reset.json()["data"]["model"] is None
    assert reset.json()["data"]["api_key_id"] is None


async def test_gemini_connectivity_probe_uses_native_api_and_header() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1beta/models/gemini-test:generateContent"
        assert request.headers["x-goog-api-key"] == "sk-test-12345678"
        assert not request.url.query
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "可用"}]}}]},
        )

    channel = ModelChannel(
        provider="gemini",
        base_url="https://generativelanguage.googleapis.com",
        api_key="sk-test-12345678",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await probe_channel(channel, "models/gemini-test", client=client)
    assert result["ok"] is True
    assert result["reply"] == "可用"
