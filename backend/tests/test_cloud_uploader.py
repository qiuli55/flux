"""账号云会话后台续期的身份校验。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from dataclasses import replace
from pathlib import Path

import pytest

from flux.cloud.session import CloudClient, CloudSession, load_session, save_session
from flux.cloud.uploader import upload_previous_run
from flux.config import Settings

SECRET = "unit-test-uploader-cloud-secret"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _token(sub: str, *, secret: str = SECRET, typ: str = "access") -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"sub": sub, "typ": typ, "iat": int(time.time()), "exp": int(time.time()) + 3600}
    signing_input = ".".join(
        _b64(json.dumps(part, separators=(",", ":"), sort_keys=True).encode())
        for part in (header, payload)
    )
    signature = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64(signature)}"


def _session(
    user_id: str, *, expired: bool = False, access_token: str | None = None
) -> CloudSession:
    return CloudSession(
        access_token=access_token or _token(user_id),
        refresh_token="unit-test-refresh-token",
        expires_at=time.time() + (-3600 if expired else 3600),
        user_id=user_id,
    )


def _configure(settings: Settings, tmp_path: Path, **updates: object) -> Settings:
    base = {
        "log_dir": str(tmp_path),
        "cloud_secret_key": SECRET,
        "cloud_login_required": True,
        "cloud_base_url": "https://cloud.invalid",
    }
    base.update(updates)
    configured = settings.model_copy(update=base)
    (tmp_path / "previous.log").write_text("previous run", encoding="utf-8")
    (tmp_path / "current.log").write_text("current run", encoding="utf-8")
    (tmp_path / "runs.json").write_text(
        json.dumps(
            [
                {"file": "previous.log", "started_at": "before", "uploaded": False},
                {"file": "current.log", "started_at": "now", "uploaded": False},
            ]
        ),
        encoding="utf-8",
    )
    return configured


def _run_upload(
    configured: Settings,
    monkeypatch: pytest.MonkeyPatch,
    previous: CloudSession,
    refreshed: CloudSession,
) -> tuple[list[CloudSession], bytes]:
    save_session(configured.cloud_session_path, previous)
    session_bytes = configured.cloud_session_path.read_bytes()
    uploads: list[CloudSession] = []

    async def fake_refresh(self: CloudClient, refresh_token: str) -> CloudSession:  # noqa: ARG001
        return refreshed

    async def fake_upload(self: CloudClient, session: CloudSession, **kwargs: object) -> None:  # noqa: ARG001
        uploads.append(session)

    monkeypatch.setattr(CloudClient, "refresh", fake_refresh)
    monkeypatch.setattr(CloudClient, "upload_log", fake_upload)
    asyncio.run(upload_previous_run(configured))
    return uploads, session_bytes


def test_refresh_identity_mismatch_does_not_save_or_upload(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _configure(settings, tmp_path)
    previous = _session("owner", expired=True)
    refreshed = _session("attacker")
    uploads, session_bytes = _run_upload(configured, monkeypatch, previous, refreshed)
    assert configured.cloud_session_path.read_bytes() == session_bytes
    assert uploads == []
    assert json.loads((tmp_path / "runs.json").read_text())[0]["uploaded"] is False


@pytest.mark.parametrize(
    "refreshed",
    [
        _session("owner", access_token=_token("owner", secret="wrong-secret")),
        _session("owner", access_token=_token("attacker")),
    ],
    ids=["invalid-signature", "sub-mismatch"],
)
def test_refresh_invalid_token_does_not_save_or_upload(
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    refreshed: CloudSession,
) -> None:
    configured = _configure(settings, tmp_path)
    previous = _session("owner", expired=True)
    uploads, session_bytes = _run_upload(configured, monkeypatch, previous, refreshed)
    assert configured.cloud_session_path.read_bytes() == session_bytes
    assert uploads == []


def test_refresh_valid_identity_and_token_saves_and_uploads(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _configure(settings, tmp_path)
    previous = _session("owner", expired=True)
    refreshed = replace(_session("owner"), refresh_token="new-refresh-token")
    uploads, _ = _run_upload(configured, monkeypatch, previous, refreshed)
    assert load_session(configured.cloud_session_path) == refreshed
    assert uploads == [refreshed]
    assert json.loads((tmp_path / "runs.json").read_text())[0]["uploaded"] is True


def test_refresh_without_secret_valid_identity_saves_and_uploads(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured = _configure(settings, tmp_path, cloud_secret_key=None)
    previous = _session("owner", expired=True)
    refreshed = replace(
        _session("owner"), access_token="opaque-desktop-token", refresh_token="new-refresh-token"
    )
    uploads, _ = _run_upload(configured, monkeypatch, previous, refreshed)
    assert load_session(configured.cloud_session_path) == refreshed
    assert uploads == [refreshed]
