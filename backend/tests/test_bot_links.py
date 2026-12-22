"""Flux-side R1 authorization, privacy, claim and revocation tests."""

from __future__ import annotations

import asyncio
import uuid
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
