"""Local desktop workspace association and conversation-scoped usage."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime.model_catalog import PROVIDER_CODEX_SUBSCRIPTION
from flux.core.billing.sources import ChatGptCodexUsageSource, SnapshotRow, SourceResult
from flux.main import create_app

DESKTOP = {"X-Flux-Desktop": "1"}
PREFIX = "/api/v1"


def test_project_tracks_the_selected_desktop_directory(
    apply_settings: Settings,
    db_schema: None,
    workspace_root: Path,
    tmp_path: Path,
) -> None:
    selected = tmp_path / "flux"
    selected.mkdir()
    (selected / "README.md").write_text("# Selected workspace", encoding="utf-8")
    settings = apply_settings.model_copy(
        update={
            "env": "local",
            "dsh_enabled": True,
            "dsh_workspace": str(workspace_root),
        }
    )
    app = create_app(settings)
    with TestClient(app) as client:
        project = client.post(f"{PREFIX}/projects", json={"name": "Flux"}).json()["data"]
        assert client.post(f"{PREFIX}/projects/local").status_code == 403
        response = client.put(
            f"{PREFIX}/workspace/root", headers=DESKTOP, json={"root": str(selected)}
        )
        assert response.json()["data"]["root"] == str(selected)
        bound = client.post(
            f"{PREFIX}/projects/local",
            headers=DESKTOP,
            params={"project_id": project["id"]},
        ).json()["data"]
        assert bound["id"] == project["id"]
        assert bound["metadata"]["local_workspace_root"] == str(selected)
        assert client.post(f"{PREFIX}/projects/local", headers=DESKTOP).json()["data"] == bound
        tree = client.get(f"{PREFIX}/projects/{bound['id']}/files").json()["data"]
        assert tree["root"] == str(selected)
        assert [entry["name"] for entry in tree["entries"]] == ["README.md"]
        dsh = client.get(f"{PREFIX}/dsh/status").json()["data"]
        assert dsh["enabled"] and dsh["workspace"] == str(selected)


def test_task_usage_uses_the_selected_subscription_and_only_its_own_tokens(
    settings: Settings,
    db_schema: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app(settings)
    fetched: list[Path] = []

    async def fake_usage(source: ChatGptCodexUsageSource) -> SourceResult:
        fetched.append(Path(source._settings.codex_account_home))
        return SourceResult(
            source="test",
            rows=[
                SnapshotRow(plan_key="codex", window_key="rolling_5h", percent=38.0),
            ],
        )

    monkeypatch.setattr(ChatGptCodexUsageSource, "fetch", fake_usage)

    with TestClient(app) as client:

        def new_task() -> uuid.UUID:
            result = client.post(
                f"{PREFIX}/tasks", json={"description": "New chat", "start": False}
            )
            assert result.status_code == 200
            return uuid.UUID(result.json()["data"]["id"])

        task, other = new_task(), new_task()
        container = app.state.container

        async def seed_account_and_usage() -> Path:
            account = await container.key_vault.create_subscription(
                PROVIDER_CODEX_SUBSCRIPTION,
                "Codex 工作用",
                ["gpt-5.5"],
            )
            service = await container.key_vault.subscription_account(account.id, account.provider)
            service.home.mkdir(parents=True, exist_ok=True)
            (service.home / "auth.json").write_text("{}", encoding="utf-8")
            await container.task_repo.set_model(task, "gpt-5.5", account.id)
            for task_id, value in [(task, 270), (other, 480)]:
                await container.billing.record_step(
                    run_id=str(uuid.uuid4()),
                    model="gpt-5.5",
                    task_id=str(task_id),
                    input_tokens=value,
                    output_tokens=10,
                )
            return service.home

        account_home = client.portal.call(seed_account_and_usage)
        for _ in range(2):
            result = client.get(f"{PREFIX}/tasks/{task}/usage")
            assert result.status_code == 200, result.text
            data = result.json()["data"]
            assert data["totals"] == {
                "records": 1,
                "input_tokens": 270,
                "output_tokens": 10,
                "total_tokens": 280,
            }
            assert data["quota"] == {
                "label": "Codex 工作用",
                "error": None,
                "windows": [{"key": "rolling_5h", "percent": 38.0, "resets_at": None}],
            }
        assert fetched == [account_home]
        other_usage = client.get(f"{PREFIX}/tasks/{other}/usage").json()["data"]
        assert other_usage["quota"] is None
        assert other_usage["totals"]["total_tokens"] == 490
