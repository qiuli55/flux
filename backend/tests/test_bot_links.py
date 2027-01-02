"""Flux-side R1 authorization, privacy, claim and revocation tests."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime
from typing import Any

from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.bot_links import FluxBotLinkService
from flux.enums import TaskStatus
from flux.main import create_app
from flux.models.task import Task

SERVICE_TOKEN = "r1-test-service-token"
OWNER = "owner-a"
PREFIX = "/api/v1"


def _client(settings: Settings) -> TestClient:
    tuned = settings.model_copy(
        update={
            "flux_bot_follow_enabled": True,
            "flux_bot_link_service_token": SERVICE_TOKEN,
            "assistant_cloud_owner_id": OWNER,
        }
    )
    return TestClient(create_app(tuned))


def _headers() -> dict[str, str]:
    return {"X-Flux-Bot-Service-Token": SERVICE_TOKEN}


def _task(client: TestClient, *, secret: str = "TOP-SECRET") -> str:
    response = client.post(
        f"{PREFIX}/tasks",
        json={"description": f"Review pull request {secret}", "start": False},
    )
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["id"])


def _create(client: TestClient, task_id: str, *, request_id: str = "request-1") -> Any:
    return client.post(
        f"{PREFIX}/bot-links",
        json={
            "task_id": task_id,
            "target_node_id": "bot-node-1",
            "target_chat_id": "private-chat-1",
            "target_user_id": OWNER,
            "fields": ["status", "progress", "attention", "verification", "result_summary"],
            "client_request_id": request_id,
        },
    )


def test_create_and_replay_return_one_link(settings: Settings, db_schema: None) -> None:
    client = _client(settings)
    task_id = _task(client)
    first = _create(client, task_id)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["metadata"]["created"] is True
    invite = body["data"]["invite_token"]
    assert invite and "." in invite
    link = body["data"]["link"]
    assert "TOP-SECRET" not in str(link)
    assert link["state"] == "active"
    replay = _create(client, task_id)
    assert replay.status_code == 200, replay.text
    assert replay.json()["metadata"]["created"] is False
    assert replay.json()["data"]["invite_token"] is None
    assert replay.json()["data"]["link"]["link_ref"] == link["link_ref"]


def test_client_contract_targets_create_fields_and_expiry(
    settings: Settings, db_schema: None
) -> None:
    client = _client(settings)
    empty = client.get(f"{PREFIX}/bot-links/targets")
    assert empty.status_code == 200, empty.text
    assert empty.json()["data"] == []

    task_id = _task(client)
    first = client.post(
        f"{PREFIX}/bot-links",
        json={
            "task_id": task_id,
            "target_id": "bot-node-1",
            "fields": ["status", "checks", "locator"],
            "expires_in": 604800,
            "client_request_id": "client-contract",
        },
    )
    assert first.status_code == 200, first.text
    body = first.json()
    data = body["data"]
    assert body["metadata"]["created"] is True
    assert data["link_ref"] == data["link"]["link_ref"]
    assert data["bot_target"] == {
        "id": data["bot_target"]["id"],
        "alias": "bot-node-1",
        "verified": False,
    }
    assert data["fields"] == ["status", "verification", "checks", "locator"]
    assert datetime.fromisoformat(data["expires_at"])
    assert data["invite"] == data["invite_token"]
    assert data["link"]["fields"] == ["status", "verification"]

    replay = client.post(
        f"{PREFIX}/bot-links",
        json={
            "task_id": task_id,
            "target_id": data["bot_target"]["id"],
            "fields": ["status", "checks", "locator"],
            "expires_in_seconds": 604800,
            "expires_in": 604800,
            "client_request_id": "client-contract",
        },
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["metadata"]["created"] is False
    assert replay.json()["data"]["invite"] is None
    assert replay.json()["data"]["bot_target"]["id"] == data["bot_target"]["id"]

    locator_only = client.post(
        f"{PREFIX}/bot-links",
        json={
            "task_id": _task(client),
            "target_id": data["bot_target"]["id"],
            "fields": ["locator"],
            "expires_in_seconds": 604800,
            "expires_in": 604800,
            "client_request_id": "client-contract-locator",
        },
    )
    assert locator_only.status_code == 200, locator_only.text
    assert locator_only.json()["data"]["link"]["fields"] == []

    mismatch = client.post(
        f"{PREFIX}/bot-links",
        json={
            "task_id": task_id,
            "target_id": "bot-node-1",
            "fields": ["locator"],
            "expires_in": 60,
            "expires_in_seconds": 61,
            "client_request_id": "mismatched-expiry",
        },
    )
    assert mismatch.status_code == 400, mismatch.text

    claimed = client.post(
        f"{PREFIX}/bot-links/claim",
        json={
            "link_ref": data["link_ref"],
            "invite_token": data["invite"],
            "claim_request_id": "claim-client-contract",
            "bot_user_id": OWNER,
        },
        headers=_headers(),
    )
    assert claimed.status_code == 200, claimed.text
    targets = client.get(f"{PREFIX}/bot-links/targets")
    assert targets.status_code == 200, targets.text
    assert targets.json()["data"] == [
        {"id": data["bot_target"]["id"], "alias": "bot-node-1", "verified": True}
    ]


def test_resolve_contract_accepts_open_and_link_refs_without_description(
    settings: Settings, db_schema: None
) -> None:
    client = _client(settings)
    task_id = _task(client, secret="PRIVATE-DESCRIPTION")
    created = _create(client, task_id)
    assert created.status_code == 200, created.text
    link = created.json()["data"]["link"]
    for ref in (link["open_ref"], link["link_ref"]):
        response = client.post(f"{PREFIX}/bot-links/resolve", json={"ref": ref})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["task_id"] == task_id
        assert data["title"] == "Flux 任务"
        assert isinstance(data["status"], str)
        assert isinstance(data["source_revision"], int)
        assert isinstance(data["checks"]["passed"], int)
        assert isinstance(data["checks"]["total"], int)
        assert data["summary"] is None
        assert data["target_version"] == data["source_revision"]
        assert "PRIVATE-DESCRIPTION" not in response.text
        assert "description" not in response.text

    legacy = client.post(f"{PREFIX}/bot-links/{link['link_ref']}/resolve")
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["data"]["title"] == "Flux 任务"


def test_revoke_response_includes_client_confirmation(settings: Settings, db_schema: None) -> None:
    client = _client(settings)
    created = _create(client, _task(client))
    link_ref = created.json()["data"]["link_ref"]
    revoked = client.delete(f"{PREFIX}/bot-links/{link_ref}")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["data"]["revoked"] is True
    assert revoked.json()["data"]["link"]["link_ref"] == link_ref


def test_snapshot_hides_task_description_paths_and_tokens(
    settings: Settings, db_schema: None
) -> None:
    client = _client(settings)
    task_id = _task(client, secret="/home/user/private/secret.pem")
    created = _create(client, task_id)
    assert created.status_code == 200, created.text
    link_ref = created.json()["data"]["link"]["link_ref"]
    response = client.get(
        f"{PREFIX}/bot-links/{link_ref}",
        params={"after_revision": 0},
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    payload = response.text
    assert "TOP-SECRET" not in payload
    assert "/home/user/private" not in payload
    assert "description" not in payload
    snapshot = response.json()["data"]["link"]["snapshot"]
    assert set(snapshot) <= {
        "work_state",
        "sync_state",
        "status",
        "progress",
        "attention",
        "verification",
        "result_summary",
        "updated_at",
        "title",
        "summary",
    }


def test_claim_is_single_use_and_request_bound(settings: Settings, db_schema: None) -> None:
    client = _client(settings)
    task_id = _task(client)
    created = _create(client, task_id)
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    link_ref = data["link"]["link_ref"]
    invite = data["invite_token"]
    first = client.post(
        f"{PREFIX}/bot-links/claim",
        json={
            "link_ref": link_ref,
            "invite_token": invite,
            "claim_request_id": "claim-1",
            "bot_user_id": OWNER,
        },
        headers=_headers(),
    )
    assert first.status_code == 200, first.text
    replay = client.post(
        f"{PREFIX}/bot-links/claim",
        json={
            "link_ref": link_ref,
            "invite_token": invite,
            "claim_request_id": "claim-1",
            "bot_user_id": OWNER,
        },
        headers=_headers(),
    )
    assert replay.status_code == 200, replay.text
    second = client.post(
        f"{PREFIX}/bot-links/claim",
        json={
            "link_ref": link_ref,
            "invite_token": invite,
            "claim_request_id": "claim-2",
            "bot_user_id": OWNER,
        },
        headers=_headers(),
    )
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "invite_consumed"


def test_service_token_is_required(settings: Settings, db_schema: None) -> None:
    client = _client(settings)
    task_id = _task(client)
    created = _create(client, task_id)
    assert created.status_code == 200, created.text
    link_ref = created.json()["data"]["link"]["link_ref"]
    denied = client.get(f"{PREFIX}/bot-links/{link_ref}")
    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == "permission_denied"


def test_revoke_removes_snapshot_and_open_reference(settings: Settings, db_schema: None) -> None:
    client = _client(settings)
    task_id = _task(client)
    created = _create(client, task_id)
    assert created.status_code == 200, created.text
    link_ref = created.json()["data"]["link"]["link_ref"]
    revoked = client.delete(f"{PREFIX}/bot-links/{link_ref}")
    assert revoked.status_code == 200, revoked.text
    body = revoked.json()["data"]["link"]
    assert body["state"] == "revoked"
    assert body["snapshot"] == {}
    after = client.get(
        f"{PREFIX}/bot-links/{link_ref}",
        params={"after_revision": 0},
        headers=_headers(),
    )
    assert after.status_code == 404, after.text
    assert after.json()["code"] == "link_revoked"


def test_real_task_terminal_state_updates_snapshot(settings: Settings, db_schema: None) -> None:
    client = _client(settings)
    task_id = _task(client)
    created = _create(client, task_id)
    assert created.status_code == 200, created.text
    link_ref = created.json()["data"]["link"]["link_ref"]
    container = client.app.state.container

    async def finish() -> None:
        async with container.session_factory() as session:
            task = await session.get(Task, uuid.UUID(task_id))
            task.status = TaskStatus.COMPLETED.value
            task.result = {"summary": "verified", "checks": [{"outcome": "passed"}]}
            await session.commit()
        await FluxBotLinkService(container.session_factory).snapshot(
            link_ref=link_ref, after_revision=0
        )

    asyncio.run(finish())
    response = client.get(
        f"{PREFIX}/bot-links/{link_ref}",
        params={"after_revision": 0},
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    snapshot = response.json()["data"]["link"]["snapshot"]
    assert snapshot["work_state"] == "completed"
    assert snapshot["result_summary"] == "verified"


def test_disabled_feature_is_closed(client: TestClient) -> None:
    task_id = _task(client)
    response = _create(client, task_id)
    assert response.status_code == 404, response.text
    assert response.json()["code"] == "feature_disabled"


def test_cloud_identity_is_used_without_configured_owner(
    settings: Settings, db_schema: None
) -> None:
    import base64
    import hashlib
    import hmac
    import json
    import time

    tuned = settings.model_copy(
        update={
            "flux_bot_follow_enabled": True,
            "flux_bot_link_service_token": SERVICE_TOKEN,
            "cloud_secret_key": "link-test-secret",
            "cloud_allowed_users": OWNER,
        }
    )
    app = create_app(tuned)

    def segment(value: bytes) -> str:
        return base64.urlsafe_b64encode(value).rstrip(b"=").decode()

    header = segment(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    now = int(time.time())
    payload = segment(
        json.dumps({"sub": OWNER, "typ": "access", "iat": now, "exp": now + 60}).encode()
    )
    signature = segment(
        hmac.new(
            tuned.cloud_secret_key.encode(),
            f"{header}.{payload}".encode(),
            hashlib.sha256,
        ).digest()
    )
    token = f"{header}.{payload}.{signature}"
    with TestClient(app) as client:
        task_id = _task(client)
        response = client.post(
            f"{PREFIX}/bot-links",
            json={
                "task_id": task_id,
                "target_node_id": "bot-node-1",
                "target_chat_id": "private-chat-1",
                "target_user_id": OWNER,
                "fields": ["status"],
                "client_request_id": "cloud-owner",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["link"]["target_user_id"] == OWNER
