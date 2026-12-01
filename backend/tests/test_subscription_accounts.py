"""多订阅账号：旧单账号登录态迁移、按账号隔离目录、按 account_id 登录 / 退出。

不启动真实 codex / claude，也不访问网络；只验证 Flux 自己的目录边界与旧接口兼容。
"""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime import claude_account as claude_module
from flux.core.agent_runtime import codex_account as codex_module
from flux.core.agent_runtime.claude_account import ClaudeAccountService, _LoginSession
from flux.core.agent_runtime.codex_account import CodexAccountService

PREFIX = "/api/v1"
CLAUDE_TOKEN = "sk-ant-oat01-" + "a1b2c3d4" * 8


def _jwt(payload: dict) -> str:
    def seg(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{seg({'alg': 'none', 'typ': 'JWT'})}.{seg(payload)}.signature"


def _write_codex_auth(
    home: Path,
    account_id: str,
    *,
    email: str = "user@example.com",
    exp: int = 1893456000,
) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    path = home / "auth.json"
    path.write_text(
        json.dumps(
            {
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
                    "access_token": f"secret-access-{account_id}",
                    "refresh_token": f"secret-refresh-{account_id}",
                }
            }
        ),
        encoding="utf-8",
    )
    return path


def _write_claude_token(home: Path, token: str = CLAUDE_TOKEN) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    path = home / "token"
    path.write_text(token + "\n", encoding="utf-8")
    return path


def _container(client: TestClient):
    return client.app.state.container  # type: ignore[attr-defined]


# --- Codex 旧布局迁移 ---


def test_legacy_codex_login_migrates_to_isolated_account_and_old_api_still_reads_it(
    client: TestClient,
) -> None:
    container = _container(client)
    settings: Settings = container.settings
    legacy_home = Path(settings.codex_account_home)
    legacy_auth = _write_codex_auth(legacy_home, "acc-legacy")

    status = client.get(f"{PREFIX}/codex-account")
    assert status.status_code == 200, status.text
    data = status.json()["data"]
    assert data["logged_in"] is True
    assert data["account_id"] == "acc-legacy"
    assert "secret-access" not in status.text

    # 旧目录登录态已迁移（移动）到按账号隔离目录，权限保持仅属主可读写。
    isolated = settings.codex_accounts_root_path / "acc-legacy" / "auth.json"
    assert isolated.is_file()
    assert not legacy_auth.exists()
    assert json.loads(isolated.read_text(encoding="utf-8"))["tokens"]["access_token"]

    listed = client.get(f"{PREFIX}/codex-accounts").json()["data"]
    assert listed["count"] == 1
    assert listed["accounts"][0]["account_id"] == "acc-legacy"
    assert listed["primary_account_id"] == "acc-legacy"


# --- Codex 多账号隔离 ---


def test_two_codex_accounts_use_different_homes_and_logout_only_affects_one(
    client: TestClient,
) -> None:
    settings: Settings = _container(client).settings
    root = settings.codex_accounts_root_path
    first = _write_codex_auth(root / "acc-a", "acc-a")
    second = _write_codex_auth(root / "acc-b", "acc-b")

    listed = client.get(f"{PREFIX}/codex-accounts").json()["data"]
    assert listed["count"] == 2
    homes = {item["account_id"]: item["home"] for item in listed["accounts"]}
    assert homes["acc-a"] != homes["acc-b"]
    assert first.parent != second.parent
    assert first.read_text(encoding="utf-8") != second.read_text(encoding="utf-8")

    logged_out = client.post(f"{PREFIX}/codex-accounts/acc-a/logout")
    assert logged_out.status_code == 200, logged_out.text
    assert logged_out.json()["data"]["removed"] is True
    assert not first.exists()
    # 另一个账号的 auth.json 完全不受影响。
    assert second.is_file()
    assert "secret-access-acc-b" in second.read_text(encoding="utf-8")

    # 旧接口仍能读到剩下那个账号（主账号 = 最近登录的可用账号）。
    status = client.get(f"{PREFIX}/codex-account").json()["data"]
    assert status["logged_in"] is True
    assert status["account_id"] == "acc-b"


def test_codex_login_pending_is_isolated_per_account(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: CodexAccountService = _container(client).codex_account
    monkeypatch.setattr(codex_module.shutil, "which", lambda binary: binary)
    service._logins["login-a"] = _LoginSession(  # noqa: SLF001 - 直接验证 pending 隔离
        login_id="login-a", process=None, account_id="acc-a", status="pending"
    )
    service._logins["login-b"] = _LoginSession(  # noqa: SLF001
        login_id="login-b", process=None, account_id="acc-b", status="pending"
    )

    async def run() -> tuple[dict, dict, dict]:
        first = await service.start_login("acc-a")
        second = await service.start_login("acc-b")
        again = await service.start_login("acc-a")
        return first, second, again

    first, second, again = asyncio.run(run())
    assert first["login_id"] == "login-a"
    assert second["login_id"] == "login-b"
    # 同一账号进行中的登录返回同一会话，不会另开一条设备码。
    assert again["login_id"] == "login-a"


# --- Claude 旧布局迁移 / 多账号 ---


def test_legacy_claude_token_migrates_and_old_api_still_reads_it(client: TestClient) -> None:
    settings: Settings = _container(client).settings
    legacy_token = _write_claude_token(Path(settings.claude_account_home))

    status = client.get(f"{PREFIX}/claude-account")
    assert status.status_code == 200, status.text
    assert status.json()["data"]["logged_in"] is True
    assert CLAUDE_TOKEN not in status.text

    isolated = settings.claude_accounts_root_path / "default" / "token"
    assert isolated.is_file()
    assert not legacy_token.exists()
    assert isolated.read_text(encoding="utf-8").strip() == CLAUDE_TOKEN

    listed = client.get(f"{PREFIX}/claude-accounts").json()["data"]
    assert listed["count"] == 1
    assert listed["accounts"][0]["account_id"] == "default"


def test_two_claude_accounts_are_isolated_and_logout_scoped(client: TestClient) -> None:
    settings: Settings = _container(client).settings
    root = settings.claude_accounts_root_path
    first = _write_claude_token(root / "acc-a", "sk-ant-oat01-" + "a" * 32)
    second = _write_claude_token(root / "acc-b", "sk-ant-oat01-" + "b" * 32)

    listed = client.get(f"{PREFIX}/claude-accounts").json()["data"]
    assert listed["count"] == 2
    homes = {item["account_id"]: item["home"] for item in listed["accounts"]}
    assert homes["acc-a"] != homes["acc-b"]

    logged_out = client.post(f"{PREFIX}/claude-accounts/acc-a/logout")
    assert logged_out.status_code == 200, logged_out.text
    assert logged_out.json()["data"]["removed"] is True
    assert not first.exists()
    assert second.is_file()

    status = client.get(f"{PREFIX}/claude-account").json()["data"]
    assert status["logged_in"] is True
    assert status["account_id"] == "acc-b"


def test_claude_login_pending_is_isolated_per_account(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: ClaudeAccountService = _container(client).claude_account
    monkeypatch.setattr(claude_module.shutil, "which", lambda binary: binary)
    service._logins["login-a"] = _LoginSession(  # noqa: SLF001 - 直接验证 pending 隔离
        login_id="login-a", process=None, account_id="acc-a", status="pending"
    )
    service._logins["login-b"] = _LoginSession(  # noqa: SLF001
        login_id="login-b", process=None, account_id="acc-b", status="pending"
    )

    async def run() -> tuple[dict, dict]:
        first = await service.start_login("acc-a")
        second = await service.start_login("acc-b")
        return first, second

    first, second = asyncio.run(run())
    assert first["login_id"] == "login-a"
    assert second["login_id"] == "login-b"


# --- 新接口语义 ---


def test_new_codex_account_login_creates_a_new_slot(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str | None, bool]] = []

    async def fake_start(
        self: CodexAccountService, account_id: str | None = None, *, new_account: bool = False
    ) -> dict[str, object]:
        calls.append((account_id, new_account))
        return {
            "login_id": "new-login",
            "account_id": account_id or "allocated",
            "status": "pending",
        }

    monkeypatch.setattr(CodexAccountService, "start_login", fake_start)

    created = client.post(f"{PREFIX}/codex-accounts/login")
    assert created.status_code == 200, created.text
    assert calls[-1] == (None, True)

    existing = client.post(f"{PREFIX}/codex-accounts/login", json={"account_id": "acc-x"})
    assert existing.status_code == 200, existing.text
    assert calls[-1] == ("acc-x", False)
