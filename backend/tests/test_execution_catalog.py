"""执行设置目录（#14）：Agent → 来源 → 模型的聚合规则。

覆盖产品裁定后的口径：
- 同名模型在不同来源下是不同条目（source_id 不同）；
- 失效来源的模型仍返回，由 status 标记不可选；
- 思考聚合直接复用 main 的 thinking_capability（none/low/medium/high）；
- ?agent= 只返回该 Agent 的来源与模型；
- Cursor / Antigravity 始终返回为不可用，不省略；
- DSH 仅在启用时出现；非法 agent 400。
"""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.main import create_app

PREFIX = "/api/v1"


def _jwt(payload: dict) -> str:
    def seg(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{seg({'alg': 'none', 'typ': 'JWT'})}.{seg(payload)}.signature"


def _write_codex_auth(
    root: Path,
    slot_id: str,
    *,
    provider_account_id: str | None = None,
    email: str = "user@example.com",
    exp: int = 1893456000,
) -> Path:
    if not _is_uuid(slot_id):
        raise AssertionError(f"账号槽必须是 UUID：{slot_id}")
    home = root / slot_id
    home.mkdir(parents=True, exist_ok=True)
    auth = {
        "tokens": {
            "id_token": _jwt(
                {
                    "email": email,
                    "exp": exp,
                    "https://api.openai.com/auth": {
                        "chatgpt_plan_type": "plus",
                        "chatgpt_account_id": provider_account_id or slot_id,
                    },
                }
            ),
            "access_token": "secret-access-token",
            "refresh_token": "secret-refresh-token",
        }
    }
    (home / "auth.json").write_text(json.dumps(auth), encoding="utf-8")
    return home


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _new_slot() -> str:
    return str(uuid.uuid4())


def test_response_never_contains_status_reason_field(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    """原因字段统一叫 unavailable_reason 且只放机器码；不得再出现 status_reason。"""
    client, _ = catalog_client
    _create_key(
        client,
        name="OpenAI",
        provider="openai",
        base_url="https://api.openai.com/v1",
        models=["gpt-5-codex"],
    )
    payload = _catalog(client)
    dumped = json.dumps(payload, ensure_ascii=False)
    assert "status_reason" not in dumped
    assert '"reason"' not in json.dumps(payload["agents"][3], ensure_ascii=False)


@pytest.fixture()
def catalog_client(
    settings: Settings, db_schema: None, tmp_path: Path
) -> Iterator[tuple[TestClient, Settings]]:
    opencode_config = tmp_path / "opencode.json"
    opencode_config.write_text(
        json.dumps(
            {
                "model": "zen/gpt-5",
                "provider": {"zen": {"models": {"gpt-5": {}, "gpt-4o": {}}}},
            }
        ),
        encoding="utf-8",
    )
    tuned = settings.model_copy(
        update={
            "codex_model": "gpt-5-codex",
            "claude_code_model": "claude-sonnet-4-5",
            "opencode_config_file": str(opencode_config),
            "dsh_enabled": False,
        }
    )
    with TestClient(create_app(tuned)) as client:
        yield client, tuned


def _create_key(
    client: TestClient,
    *,
    name: str,
    provider: str,
    models: list[str],
    base_url: str = "",
) -> dict:
    response = client.post(
        f"{PREFIX}/keys",
        json={
            "name": name,
            "provider": provider,
            "base_url": base_url,
            "api_key": "sk-test-12345678",
            "models": models,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _catalog(client: TestClient, agent: str | None = None) -> dict:
    params = {"agent": agent} if agent else None
    response = client.get(f"{PREFIX}/execution/catalog", params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _agent(catalog: dict, key: str) -> dict:
    return next(item for item in catalog["agents"] if item["agent"] == key)


def _source(agent: dict, source_id: str) -> dict:
    return next(item for item in agent["sources"] if item["source_id"] == source_id)


# --- 来源与模型 ---


def test_same_model_in_two_key_sources_is_two_distinct_entries(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    client, _ = catalog_client
    first = _create_key(
        client,
        name="OpenAI 工作号",
        provider="openai",
        base_url="https://api.openai.com/v1",
        models=["gpt-5-codex"],
    )
    second = _create_key(
        client,
        name="OpenAI 备用",
        provider="openai",
        base_url="https://api.openai.com/v1",
        models=["gpt-5-codex"],
    )

    agent = _agent(_catalog(client, "codex"), "codex")
    sources = {item["source_id"]: item for item in agent["sources"]}
    assert f"key:{first['id']}" in sources
    assert f"key:{second['id']}" in sources
    assert first["id"] != second["id"]
    for source in (sources[f"key:{first['id']}"], sources[f"key:{second['id']}"]):
        assert [model["model"] for model in source["models"]] == ["gpt-5-codex"]


def test_unprobed_and_probe_failed_sources_stay_selectable(
    catalog_client: tuple[TestClient, Settings],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, tuned = catalog_client
    unprobed = _create_key(
        client,
        name="未检查",
        provider="openai",
        base_url="https://api.openai.com/v1",
        models=["gpt-5-codex"],
    )
    failed = _create_key(
        client,
        name="检查失败",
        provider="openai",
        base_url="https://api.openai.com/v1",
        models=["gpt-5-codex"],
    )
    expired_slot = _new_slot()
    expired_home = _write_codex_auth(tuned.codex_accounts_root_path, expired_slot)
    (expired_home / ".auth_expired").write_text("2026-12-02T00:00:00+00:00\n", encoding="utf-8")

    async def fake_probe(vault: object, key_id: str) -> dict[str, object]:
        return {"ok": False, "skipped": False, "error_code": "provider_auth_error"}

    monkeypatch.setattr("flux.api.v1.keys.probe_vault_key", fake_probe)
    assert client.post(f"{PREFIX}/keys/{failed['id']}/probe").status_code == 200

    agent = _agent(_catalog(client, "codex"), "codex")
    unprobed_source = _source(agent, f"key:{unprobed['id']}")
    failed_source = _source(agent, f"key:{failed['id']}")
    expired_source = _source(agent, f"account:{expired_slot}")

    # unprobed / probe_failed 都可选，模型不因来源状态而消失。
    assert unprobed_source["models"]
    assert failed_source["models"]
    assert expired_source["models"]
    assert unprobed_source["status"] == "unprobed"
    assert unprobed_source["selectable"] is True
    assert unprobed_source["warning"] is None
    assert unprobed_source["unavailable_reason"] is None
    assert failed_source["status"] == "probe_failed"
    assert failed_source["selectable"] is True
    assert failed_source["warning"] == {
        "code": "probe_failed",
        "message": "上次检查没有通过，仍可尝试使用",
    }
    # 只有 Run 鉴权错误被动标记的账号才不可选。
    assert expired_source["status"] == "auth_expired"
    assert expired_source["selectable"] is False
    assert expired_source["unavailable_reason"] == "auth_expired"
    assert expired_source["warning"] is None


def test_id_token_expiry_does_not_mark_auth_expired(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    """id_token.exp 已过（exp=1）不再推导 auth_expired：目录里仍是 logged_in。"""
    client, tuned = catalog_client
    slot = _new_slot()
    _write_codex_auth(tuned.codex_accounts_root_path, slot, exp=1)

    source = _source(_agent(_catalog(client, "codex"), "codex"), f"account:{slot}")
    assert source["status"] == "logged_in"
    assert source["selectable"] is True
    assert source["unavailable_reason"] is None


def test_thinking_matches_main_capability_endpoint(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    client, _ = catalog_client
    key = _create_key(
        client,
        name="思考能力",
        provider="openai",
        base_url="https://api.openai.com/v1",
        models=["gpt-5-codex", "gpt-4o"],
    )
    agent = _agent(_catalog(client, "codex"), "codex")
    models = {item["model"]: item for item in _source(agent, f"key:{key['id']}")["models"]}

    supported = models["gpt-5-codex"]["thinking"]
    expected = client.get(
        f"{PREFIX}/agent-runtime/thinking",
        params={"runtime": "codex", "model": "gpt-5-codex"},
    ).json()["data"]
    assert supported == expected
    assert supported["supported"] is True
    assert [item["value"] for item in supported["levels"]] == ["none", "low", "medium", "high"]

    unsupported = models["gpt-4o"]["thinking"]
    assert unsupported["supported"] is False
    assert "不支持思考档位" in unsupported["reason"]


def test_agent_query_only_returns_that_agents_sources_and_models(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    client, tuned = catalog_client
    codex_key = _create_key(
        client,
        name="OpenAI",
        provider="openai",
        base_url="https://api.openai.com/v1",
        models=["gpt-5-codex"],
    )
    claude_key = _create_key(
        client,
        name="Anthropic",
        provider="anthropic",
        base_url="https://api.anthropic.com",
        models=["claude-sonnet-4-5"],
    )
    slot = _new_slot()
    _write_codex_auth(tuned.codex_accounts_root_path, slot)

    catalog = _catalog(client, "codex")
    assert [item["agent"] for item in catalog["agents"]] == ["codex"]
    agent = catalog["agents"][0]
    source_ids = {item["source_id"] for item in agent["sources"]}
    assert f"key:{codex_key['id']}" in source_ids
    assert f"key:{claude_key['id']}" not in source_ids
    assert f"account:{slot}" in source_ids

    claude = _agent(_catalog(client, "claude"), "claude")
    claude_sources = {item["source_id"] for item in claude["sources"]}
    assert f"key:{claude_key['id']}" in claude_sources
    assert f"key:{codex_key['id']}" not in claude_sources


def test_cursor_and_antigravity_are_always_present_but_unsupported(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    client, _ = catalog_client
    catalog = _catalog(client)
    keys = [item["agent"] for item in catalog["agents"]]
    assert keys == ["claude", "codex", "opencode", "cursor", "antigravity"]

    for name in ("cursor", "antigravity"):
        agent = _agent(catalog, name)
        assert agent["availability"] == "unsupported"
        assert agent["unavailable_reason"] == "not_integrated"
        assert agent["sources"] == []


def test_not_installed_uses_machine_code(
    catalog_client: tuple[TestClient, Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = catalog_client
    monkeypatch.setattr(
        "flux.core.agent_runtime.execution_catalog.runtime_binary_found",
        lambda settings, runtime: False,
    )
    agent = _agent(_catalog(client, "codex"), "codex")
    assert agent["availability"] == "not_installed"
    assert agent["unavailable_reason"] == "not_installed"


def test_dsh_only_appears_when_enabled(
    catalog_client: tuple[TestClient, Settings], settings: Settings
) -> None:
    client, _ = catalog_client
    assert "dsh" not in [item["agent"] for item in _catalog(client)["agents"]]

    # 关闭时 ?agent=dsh 属于非法值。
    disabled = client.get(f"{PREFIX}/execution/catalog", params={"agent": "dsh"})
    assert disabled.status_code == 400

    enabled_settings = settings.model_copy(
        update={"dsh_enabled": True, "dsh_model": "deepseek-v4-flash"}
    )
    with TestClient(create_app(enabled_settings)) as enabled_client:
        catalog = _catalog(enabled_client)
        dsh = _agent(catalog, "dsh")
        assert dsh["display_name"] == "DSH"
        assert dsh["availability"] == "available"
        # 顺序：产品五个之后追加 DSH。
        assert [item["agent"] for item in catalog["agents"]][-1] == "dsh"


def test_invalid_agent_query_returns_400_in_chinese(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    client, _ = catalog_client
    response = client.get(f"{PREFIX}/execution/catalog", params={"agent": "gpt"})
    assert response.status_code == 400, response.text
    assert "不支持的执行 Agent" in response.json()["message"]


# --- 探测结果与目录联动 ---


def test_edit_after_probe_makes_catalog_source_unprobed(
    catalog_client: tuple[TestClient, Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = catalog_client
    key = _create_key(
        client,
        name="目录联动",
        provider="openai",
        base_url="https://api.openai.com/v1",
        models=["gpt-5-codex"],
    )

    async def fake_probe(vault: object, key_id: str) -> dict[str, object]:
        return {"ok": True, "skipped": False, "model": "gpt-5-codex", "latency_ms": 12}

    monkeypatch.setattr("flux.api.v1.keys.probe_vault_key", fake_probe)
    assert client.post(f"{PREFIX}/keys/{key['id']}/probe").status_code == 200

    agent = _agent(_catalog(client, "codex"), "codex")
    source = _source(agent, f"key:{key['id']}")
    assert source["status"] == "probe_passed"
    assert source["last_probe_at"]
    assert source["models"]

    assert (
        client.patch(f"{PREFIX}/keys/{key['id']}", json={"models": ["gpt-5-codex"]}).status_code
        == 200
    )
    source = _source(_agent(_catalog(client, "codex"), "codex"), f"key:{key['id']}")
    assert source["status"] == "unprobed"
    assert source["last_probe_at"] is None
    assert source["models"]


def test_opencode_native_source_uses_runtime_own_models(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    client, _ = catalog_client
    agent = _agent(_catalog(client, "opencode"), "opencode")
    native = _source(agent, "native:opencode")
    assert native["kind"] == "native"
    assert native["display_name"] == "OpenCode 自带"
    assert native["status"] == "ready"
    assert native["selectable"] is True
    assert native["unavailable_reason"] is None
    assert native["warning"] is None
    assert native["fix_route"] is None
    assert native["models"]
    assert all(model["thinking"] for model in native["models"])


def test_opencode_without_native_models_or_keys_has_empty_sources(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    from flux.main import create_app

    _, tuned = catalog_client
    bare = tuned.model_copy(update={"opencode_config_file": ""})
    with TestClient(create_app(bare)) as bare_client:
        agent = _agent(_catalog(bare_client, "opencode"), "opencode")
        assert agent["sources"] == []


def test_two_account_bars_return_the_same_models(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    client, tuned = catalog_client
    first = _new_slot()
    second = _new_slot()
    _write_codex_auth(tuned.codex_accounts_root_path, first, email="a@example.com")
    _write_codex_auth(tuned.codex_accounts_root_path, second, email="b@example.com")
    # 运行时固定主账号：显式把 first 设为 primary，不靠 mtime 推导。
    assert client.post(f"{PREFIX}/codex-accounts/{first}/primary").status_code == 200

    agent = _agent(_catalog(client, "codex"), "codex")
    first_source = _source(agent, f"account:{first}")
    second_source = _source(agent, f"account:{second}")
    assert first_source["models"] == second_source["models"]
    assert [model["model"] for model in first_source["models"]] == ["gpt-5-codex"]
    assert first_source["selectable"] is True
    assert first_source["unavailable_reason"] is None
    assert second_source["selectable"] is False
    assert second_source["unavailable_reason"] == "not_primary"


def test_only_primary_claude_account_is_selectable(
    catalog_client: tuple[TestClient, Settings],
) -> None:
    client, tuned = catalog_client
    first = _new_slot()
    second = _new_slot()
    for slot in (first, second):
        home = tuned.claude_accounts_root_path / slot
        home.mkdir(parents=True)
        (home / "token").write_text("sk-ant-oat01-" + slot * 2, encoding="utf-8")
    assert client.post(f"{PREFIX}/claude-accounts/{first}/primary").status_code == 200

    agent = _agent(_catalog(client, "claude"), "claude")
    assert _source(agent, f"account:{first}")["selectable"] is True
    assert _source(agent, f"account:{first}")["unavailable_reason"] is None
    assert _source(agent, f"account:{second}")["selectable"] is False
    assert _source(agent, f"account:{second}")["unavailable_reason"] == "not_primary"
    # 非主账号模型仍返回，只标不可选。
    assert _source(agent, f"account:{second}")["models"]
