from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from flux.core.agent_runtime.runtimes import sdk
from flux.core.agent_runtime.runtimes.routing import execution_backend_for
from flux.core.runtime_updates.resolver import resolve_runtime
from flux.errors import ConflictError


def _settings(*, sdk_enabled_runtimes: str = "codex") -> SimpleNamespace:
    return SimpleNamespace(
        agent_sdk_only=False,
        sdk_enabled_runtimes=sdk_enabled_runtimes,
        node_binary="",
        commerce_device_id="test-node",
    )


def _inspection(state: str, *, version: str | None = None, reason: str = ""):
    return sdk.SdkInspection(
        runtime_id="codex",
        state=state,
        sdk_version=version,
        reason_code=reason,
        message=reason,
    )


def test_inventory_uses_sdk_fact_not_global_cli_version(monkeypatch) -> None:
    settings = _settings()
    installation = SimpleNamespace(
        status="READY",
        version="9.9.9",
        path="/usr/local/bin/codex",
        auth_status="ok",
    )
    monkeypatch.setattr(
        sdk,
        "inspect_sdk",
        lambda _runtime_id: _inspection("ready", version="0.174.0"),
    )

    item = resolve_runtime(
        settings,
        "codex",
        installation=installation,
        last_execution={
            "created_at": "2026-12-18T10:00:00+00:00",
            "sdk_version": "0.174.0",
        },
    )

    assert execution_backend_for(settings, "codex") == "sdk"
    assert item["execution_backend"] == "sdk"
    assert item["runtime_state"] == "ready"
    assert item["sdk_version"] == "0.174.0"
    assert item["cli_version"] == "9.9.9"
    assert item["last_execution_version"] == "0.174.0"


def test_frozen_backend_reports_missing_sdk_even_with_cli(monkeypatch) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sdk.shutil, "which", lambda _name: "/usr/local/bin/codex")

    inspection = sdk.inspect_sdk("codex")

    assert inspection.state == "missing"
    assert inspection.reason_code == "frozen_without_worker"
    assert inspection.sdk_version is None


async def test_stale_ready_installation_does_not_make_sdk_runnable(container, monkeypatch) -> None:
    container.settings.sdk_enabled_runtimes = "codex"
    row = SimpleNamespace(status="READY", version="9.9.9", path="/bin/codex", auth_status="ok")
    container.installations.get = lambda _name: _async_value(row)  # type: ignore[method-assign]
    monkeypatch.setattr(
        sdk,
        "inspect_sdk",
        lambda _runtime_id: _inspection("missing", reason="frozen_without_worker"),
    )

    item = resolve_runtime(container.settings, "codex", installation=row)
    assert item["runtime_state"] == "missing"

    with pytest.raises(ConflictError) as caught:
        await container.task_run_service.require_ready("codex")
    assert caught.value.code == "sdk_unavailable"


def test_no_catalog_is_unconfigured_and_has_no_update_actions(monkeypatch) -> None:
    settings = _settings(sdk_enabled_runtimes="")
    monkeypatch.setattr(
        sdk,
        "inspect_sdk",
        lambda _runtime_id: _inspection("unsupported", reason="runtime_not_sdk"),
    )
    item = resolve_runtime(settings, "codex", installation=None)
    assert item["execution_backend"] == "legacy_cli"
    assert item["catalog_state"] == "unconfigured"
    assert item["update_state"] == "unknown"
    assert item["allowed_actions"] == []
    assert item["recommended_release_id"] is None


def test_runtime_inventory_api_is_read_only(client, monkeypatch) -> None:
    container = client.app.state.container
    container.settings.sdk_enabled_runtimes = "codex"
    monkeypatch.setattr(
        sdk,
        "inspect_sdk",
        lambda _runtime_id: _inspection("ready", version="0.174.0"),
    )

    response = client.get("/api/v1/runtime-updates/inventory")

    assert response.status_code == 200, response.text
    payload = response.json()["data"]
    assert payload["catalog_state"] == "unconfigured"
    codex = next(item for item in payload["items"] if item["runtime_id"] == "codex")
    assert codex["execution_backend"] == "sdk"
    assert codex["sdk_version"] == "0.174.0"
    assert codex["allowed_actions"] == []


async def _async_value(value):
    return value
