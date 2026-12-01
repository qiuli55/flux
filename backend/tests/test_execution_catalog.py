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
    account_id: str,
    *,
    email: str = "user@example.com",
    exp: int = 1893456000,
) -> None:
    home = root / account_id
    home.mkdir(parents=True, exist_ok=True)
    auth = {
        "tokens": {
            "id_token": _jwt(
                {
                    "email": email,
                    "exp": exp,
                    "https://api.openai.com/auth": {
                        "chatgpt_plan_type": "plus",
                        "chatgpt_account_id": account_id,
                    },
                }
            ),
            "access_token": "secret-access-token",
            "refresh_token": "secret-refresh-token",
        }
    }
    (home / "auth.json").write_text(json.dumps(auth), encoding="utf-8")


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


def test_invalid_sources_still_return_models_but_are_marked_unselectable(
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
    _write_codex_auth(tuned.codex_accounts_root_path, "acc-expired", exp=1)

    async def fake_probe(vault: object, key_id: str) -> dict[str, object]:
        return {"ok": False, "skipped": False, "error_code": "provider_auth_error"}

    monkeypatch.setattr("flux.api.v1.keys.probe_vault_key", fake_probe)
    assert client.post(f"{PREFIX}/keys/{failed['id']}/probe").status_code == 200

    agent = _agent(_catalog(client, "codex"), "codex")
    unprobed_source = _source(agent, f"key:{unprobed['id']}")
    failed_source = _source(agent, f"key:{failed['id']}")
    expired_source = _source(agent, "account:acc-expired")

    # 模型不因来源失效而消失，只由 status 标记不可选。
    assert unprobed_source["models"]
    assert failed_source["models"]
    assert expired_source["models"]
    assert unprobed_source["status"] == "unprobed"
    assert failed_source["status"] == "probe_failed"
    assert expired_source["status"] == "auth_expired"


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
    _write_codex_auth(tuned.codex_accounts_root_path, "acc-codex")

    catalog = _catalog(client, "codex")
    assert [item["agent"] for item in catalog["agents"]] == ["codex"]
    agent = catalog["agents"][0]
    source_ids = {item["source_id"] for item in agent["sources"]}
    assert f"key:{codex_key['id']}" in source_ids
    assert f"key:{claude_key['id']}" not in source_ids
    assert "account:acc-codex" in source_ids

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
        assert agent["unavailable_reason"]
        assert agent["sources"] == []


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
