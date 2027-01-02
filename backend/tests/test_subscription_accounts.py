"""多订阅账号：UUID 槽、重复登录就地更新、显式 primary 与被动 auth_expired。

不启动真实 codex / claude，也不访问网络；只验证 Flux 自己的目录边界与旧接口兼容。
"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime import claude_account as claude_module
from flux.core.agent_runtime import codex_account as codex_module
from flux.core.agent_runtime.claude_account import ClaudeAccountService
from flux.core.agent_runtime.claude_account import _LoginSession as ClaudeLoginSession
from flux.core.agent_runtime.codex_account import CodexAccountService
from flux.core.agent_runtime.codex_account import _LoginSession as CodexLoginSession

PREFIX = "/api/v1"
CLAUDE_TOKEN = "sk-ant-oat01-" + "a1b2c3d4" * 8


def _jwt(payload: dict) -> str:
    def seg(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{seg({'alg': 'none', 'typ': 'JWT'})}.{seg(payload)}.signature"


def _write_codex_auth(
    home: Path,
    provider_account_id: str,
    *,
    email: str = "user@example.com",
    exp: int = 1893456000,
    access_token: str | None = None,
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
                                "chatgpt_account_id": provider_account_id,
                            },
                        }
                    ),
                    "access_token": access_token or f"secret-access-{provider_account_id}",
                    "refresh_token": f"secret-refresh-{provider_account_id}",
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


def _new_slot() -> str:
    return str(uuid.uuid4())


def _container(client: TestClient):
    return client.app.state.container  # type: ignore[attr-defined]


def _is_uuid(value: str) -> bool:
    try:
        return str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _codex_session(staging: str, target: str = "") -> CodexLoginSession:
    return CodexLoginSession(
        login_id="login-test",
        process=None,
        account_id=staging,
        target_account_id=target,
    )


def _claude_session(staging: str, target: str = "") -> ClaudeLoginSession:
    return ClaudeLoginSession(
        login_id="login-test",
        process=None,
        account_id=staging,
        target_account_id=target,
    )


# --- C.1：UUID 槽 / 旧布局迁移 / 非法 id ---


def test_new_account_slots_are_uuids(tmp_path: Path) -> None:
    service = CodexAccountService(
        Settings(env="test", codex_accounts_root=str(tmp_path / "codex-accounts"))
    )
    assert _is_uuid(service._allocate_account_id())  # noqa: SLF001
    claude = ClaudeAccountService(
        Settings(env="test", claude_accounts_root=str(tmp_path / "claude-accounts"))
    )
    assert _is_uuid(claude._allocate_account_id())  # noqa: SLF001


def test_legacy_codex_login_migrates_to_uuid_slot_and_old_api_still_reads_it(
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
    assert _is_uuid(data["account_id"])
    assert data["provider_account_id"] == "acc-legacy"
    assert "secret-access" not in status.text

    isolated = settings.codex_accounts_root_path / data["account_id"] / "auth.json"
    assert isolated.is_file()
    assert not legacy_auth.exists()
    # 槽目录名是 UUID，不是服务方账号 id。
    assert _is_uuid(isolated.parent.name)
    meta = json.loads((isolated.parent / "meta.json").read_text(encoding="utf-8"))
    assert meta["provider_account_id"] == "acc-legacy"

    listed = client.get(f"{PREFIX}/codex-accounts").json()["data"]
    assert listed["count"] == 1
    assert listed["accounts"][0]["account_id"] == data["account_id"]
    assert listed["primary_account_id"] == data["account_id"]
    assert listed["accounts"][0]["primary"] is True


def test_legacy_claude_token_migrates_to_uuid_slot(client: TestClient) -> None:
    settings: Settings = _container(client).settings
    legacy_token = _write_claude_token(Path(settings.claude_account_home))

    status = client.get(f"{PREFIX}/claude-account")
    assert status.status_code == 200, status.text
    account_id = status.json()["data"]["account_id"]
    assert _is_uuid(account_id)
    assert CLAUDE_TOKEN not in status.text

    isolated = settings.claude_accounts_root_path / account_id / "token"
    assert isolated.is_file()
    assert not legacy_token.exists()
    assert isolated.read_text(encoding="utf-8").strip() == CLAUDE_TOKEN

    listed = client.get(f"{PREFIX}/claude-accounts").json()["data"]
    assert listed["count"] == 1
    assert listed["accounts"][0]["account_id"] == account_id


def test_invalid_account_id_is_rejected(client: TestClient) -> None:
    for bad in ("default", "acc-a", "not-a-uuid"):
        response = client.get(f"{PREFIX}/codex-accounts/{bad}")
        assert response.status_code == 422, (bad, response.text)
        assert response.json()["code"] == "validation_error"
        assert "账号 id" in response.json()["message"]

    # 路径穿越形态在路由归一化前就会被同一套校验挡住。
    from flux.core.agent_runtime.claude_account import _safe_account_id
    from flux.errors import ValidationError

    for bad in ("..", "../etc", "/etc/passwd", "a/b"):
        with pytest.raises(ValidationError):
            _safe_account_id(bad)


# --- C.2：重复登录就地更新 / 永不覆盖别的槽 ---


def test_same_codex_account_relogin_updates_original_slot_in_place(client: TestClient) -> None:
    service: CodexAccountService = _container(client).codex_account
    original = _new_slot()
    _write_codex_auth(service.account_home(original), "acc-same", access_token="old-token")
    service._write_meta(original, provider_account_id="acc-same")  # noqa: SLF001
    service.set_primary(original)

    staging = _new_slot()
    _write_codex_auth(
        service._staging_home(staging),  # noqa: SLF001
        "acc-same",
        access_token="new-token",
    )
    session = _codex_session(staging)

    service._settle(session, 0)  # noqa: SLF001

    assert session.status == "success"
    assert session.updated is True
    assert session.final_account_id == original
    assert service.primary_account_id() == original
    assert not service._staging_home(staging).exists()  # noqa: SLF001
    stored = json.loads((service.account_home(original) / "auth.json").read_text(encoding="utf-8"))
    assert stored["tokens"]["access_token"] == "new-token"
    # 不会多出第二个账号槽。
    assert service._account_ids() == [original]  # noqa: SLF001


def test_legacy_first_login_deduplicates_existing_primary_slot(client: TestClient) -> None:
    service: CodexAccountService = _container(client).codex_account
    original = _new_slot()
    _write_codex_auth(service.account_home(original), "acc-same", access_token="old-token")
    service._write_meta(original, provider_account_id="acc-same")  # noqa: SLF001
    service.set_primary(original)
    staging = _new_slot()
    _write_codex_auth(
        service._staging_home(staging),  # noqa: SLF001
        "acc-same",
        access_token="new-token",
    )
    # 旧接口没有 account_id/new_account 语义，登录完成前不预绑定主槽。
    session = _codex_session(staging)

    service._settle(session, 0)  # noqa: SLF001

    assert session.status == "success"
    assert session.updated is True
    assert session.final_account_id == original
    assert service._account_ids() == [original]  # noqa: SLF001
    stored = json.loads((service.account_home(original) / "auth.json").read_text())
    assert stored["tokens"]["access_token"] == "new-token"


def test_profile_logout_cancels_pending_login_and_prevents_late_restore(
    tmp_path: Path,
) -> None:
    service = CodexAccountService(Settings(env="test"), home=tmp_path / "profile")
    staging = _new_slot()
    _write_codex_auth(service._staging_home(staging), "acc-profile")  # noqa: SLF001

    class Process:
        terminated = False

        def terminate(self) -> None:
            self.terminated = True

    process = Process()
    session = _codex_session(staging)
    session.process = process
    session.status = "pending"
    service._logins[session.login_id] = session  # noqa: SLF001

    asyncio.run(service.logout())
    service._settle(session, 0)  # noqa: SLF001

    assert process.terminated is True
    assert session.status == "cancelled"
    assert not service.auth_path.exists()
    assert not service._staging_home(staging).exists()  # noqa: SLF001


def test_codex_login_with_different_provider_account_never_overwrites_named_slot(
    client: TestClient,
) -> None:
    service: CodexAccountService = _container(client).codex_account
    requested = _new_slot()
    _write_codex_auth(service.account_home(requested), "acc-a", access_token="keep-a")
    service._write_meta(requested, provider_account_id="acc-a")  # noqa: SLF001
    service.set_primary(requested)

    staging = _new_slot()
    _write_codex_auth(service._staging_home(staging), "acc-b")  # noqa: SLF001
    session = _codex_session(staging, target=requested)

    service._settle(session, 0)  # noqa: SLF001

    assert session.updated is False
    assert session.final_account_id == staging
    assert "不一致" in session.message
    # 原槽一个字节都没被改，主账号也不变。
    kept = json.loads((service.account_home(requested) / "auth.json").read_text(encoding="utf-8"))
    assert kept["tokens"]["access_token"] == "keep-a"
    assert service.primary_account_id() == requested
    assert set(service._account_ids()) == {requested, staging}  # noqa: SLF001


def test_claude_same_token_updates_in_place_different_token_creates_new_slot(
    client: TestClient,
) -> None:
    service: ClaudeAccountService = _container(client).claude_account
    original = _new_slot()
    _write_claude_token(service.account_home(original), CLAUDE_TOKEN)
    service.set_primary(original)

    # 同一令牌：就地更新原槽，UUID / primary 不变。
    staging = _new_slot()
    service._save_token(CLAUDE_TOKEN, staging)  # noqa: SLF001
    session = _claude_session(staging)
    session.token_captured = True
    service._settle(session, 0)  # noqa: SLF001
    assert session.updated is True
    assert session.final_account_id == original
    assert service.primary_account_id() == original
    assert not service._staging_home(staging).exists()  # noqa: SLF001

    # 不同令牌：暂存槽成为新账号，绝不覆盖原槽。
    other_token = "sk-ant-oat01-" + "b" * 32
    staging2 = _new_slot()
    service._save_token(other_token, staging2)  # noqa: SLF001
    session2 = _claude_session(staging2)
    session2.token_captured = True
    service._settle(session2, 0)  # noqa: SLF001
    assert session2.updated is False
    assert session2.final_account_id == staging2
    assert service.token(original) == CLAUDE_TOKEN
    assert service.token(staging2) == other_token
    assert service.primary_account_id() == original


def test_claude_explicit_slot_relogin_updates_that_slot(client: TestClient) -> None:
    """Claude 令牌读不出服务方账号 id：显式指定原槽时按调用方意图就地更新。"""
    service: ClaudeAccountService = _container(client).claude_account
    original = _new_slot()
    _write_claude_token(service.account_home(original), CLAUDE_TOKEN)
    service.set_primary(original)

    new_token = "sk-ant-oat01-" + "c" * 32
    staging = _new_slot()
    service._save_token(new_token, staging)  # noqa: SLF001
    session = _claude_session(staging, target=original)
    session.token_captured = True
    service._settle(session, 0)  # noqa: SLF001

    assert session.updated is True
    assert session.final_account_id == original
    assert service.token(original) == new_token
    assert service.primary_account_id() == original
    assert not service._staging_home(staging).exists()  # noqa: SLF001


# --- C.3：显式 primary / 列表 / 退出提示 ---


def test_primary_marker_does_not_drift_after_new_login_or_relogin(client: TestClient) -> None:
    service: CodexAccountService = _container(client).codex_account
    first = _new_slot()
    second = _new_slot()
    _write_codex_auth(service.account_home(first), "acc-first")
    _write_codex_auth(service.account_home(second), "acc-second")

    # 多账号无标记：按最近登录初始化一次并落盘。
    initialized = service.primary_account_id()
    assert initialized in {first, second}
    marker_before = service.primary_marker_path.read_text(encoding="utf-8").strip()

    # 更新第一个账号（同一服务方账号重新登录）不抢 primary。
    staging = _new_slot()
    _write_codex_auth(service._staging_home(staging), "acc-first")  # noqa: SLF001
    service._settle(_codex_session(staging), 0)  # noqa: SLF001
    assert service.primary_account_id() == initialized
    assert service.primary_marker_path.read_text(encoding="utf-8").strip() == marker_before


def test_post_primary_switches_and_old_api_reads_it(client: TestClient) -> None:
    service: CodexAccountService = _container(client).codex_account
    first = _new_slot()
    second = _new_slot()
    _write_codex_auth(service.account_home(first), "acc-first")
    _write_codex_auth(service.account_home(second), "acc-second")

    switched = client.post(f"{PREFIX}/codex-accounts/{second}/primary")
    assert switched.status_code == 200, switched.text
    assert switched.json()["data"]["primary_account_id"] == second

    status = client.get(f"{PREFIX}/codex-account").json()["data"]
    assert status["account_id"] == second
    listed = client.get(f"{PREFIX}/codex-accounts").json()["data"]
    primaries = [item["account_id"] for item in listed["accounts"] if item["primary"]]
    assert primaries == [second]
    assert listed["primary_account_id"] == second

    missing = client.post(f"{PREFIX}/codex-accounts/{_new_slot()}/primary")
    assert missing.status_code == 404, missing.text

    empty = _new_slot()
    (service.account_home(empty)).mkdir(parents=True, exist_ok=True)
    not_logged_in = client.post(f"{PREFIX}/codex-accounts/{empty}/primary")
    assert not_logged_in.status_code == 422, not_logged_in.text
    assert "还没有完成登录" in not_logged_in.json()["message"]


def test_claude_post_primary_switches(client: TestClient) -> None:
    service: ClaudeAccountService = _container(client).claude_account
    first = _new_slot()
    second = _new_slot()
    _write_claude_token(service.account_home(first), "sk-ant-oat01-" + "a" * 32)
    _write_claude_token(service.account_home(second), "sk-ant-oat01-" + "b" * 32)

    switched = client.post(f"{PREFIX}/claude-accounts/{second}/primary")
    assert switched.status_code == 200, switched.text
    assert client.get(f"{PREFIX}/claude-account").json()["data"]["account_id"] == second
    missing = client.post(f"{PREFIX}/claude-accounts/{_new_slot()}/primary")
    assert missing.status_code == 404


def test_logout_primary_returns_primary_changed_and_promotes_last_used(
    client: TestClient,
) -> None:
    service: CodexAccountService = _container(client).codex_account
    primary = _new_slot()
    other = _new_slot()
    _write_codex_auth(service.account_home(primary), "acc-primary")
    _write_codex_auth(service.account_home(other), "acc-other")
    service.set_primary(primary)
    service.touch_last_used(other)

    response = client.post(f"{PREFIX}/codex-accounts/{primary}/logout")
    assert response.status_code == 200, response.text
    changed = response.json()["data"]["primary_changed"]
    assert changed["from"] == primary
    assert changed["to"] == other
    assert "主账号" in changed["message"]
    assert service.primary_account_id() == other
    assert not service.account_home(primary).exists()


def test_logout_non_primary_does_not_change_primary(client: TestClient) -> None:
    service: CodexAccountService = _container(client).codex_account
    primary = _new_slot()
    other = _new_slot()
    _write_codex_auth(service.account_home(primary), "acc-primary")
    _write_codex_auth(service.account_home(other), "acc-other")
    service.set_primary(primary)

    response = client.post(f"{PREFIX}/codex-accounts/{other}/logout")
    assert response.status_code == 200, response.text
    assert "primary_changed" not in response.json()["data"]
    assert service.primary_account_id() == primary


def test_logout_last_account_clears_primary_marker(client: TestClient) -> None:
    service: ClaudeAccountService = _container(client).claude_account
    only = _new_slot()
    _write_claude_token(service.account_home(only), CLAUDE_TOKEN)
    service.set_primary(only)

    response = client.post(f"{PREFIX}/claude-accounts/{only}/logout")
    assert response.status_code == 200, response.text
    changed = response.json()["data"]["primary_changed"]
    assert changed["to"] is None
    assert service.primary_account_id() is None
    assert not service.primary_marker_path.exists()


# --- C.4：auth_expired 只由被动标记产生 ---


def test_id_token_expiry_does_not_mark_auth_expired(client: TestClient) -> None:
    service: CodexAccountService = _container(client).codex_account
    slot = _new_slot()
    _write_codex_auth(service.account_home(slot), "acc-old", exp=1)

    status = service.status(slot)
    assert status["logged_in"] is True
    assert status["expires_at"]
    assert status["auth_expired"] is False


def test_mark_auth_expired_is_passive_and_cleared_by_relogin(client: TestClient) -> None:
    service: ClaudeAccountService = _container(client).claude_account
    slot = _new_slot()
    _write_claude_token(service.account_home(slot), CLAUDE_TOKEN)

    service.mark_auth_expired(slot)
    assert service.status(slot)["auth_expired"] is True

    staging = _new_slot()
    service._save_token(CLAUDE_TOKEN, staging)  # noqa: SLF001
    session = _claude_session(staging)
    session.token_captured = True
    service._settle(session, 0)  # noqa: SLF001
    assert service.status(slot)["auth_expired"] is False


def test_no_active_account_probe_routes_were_added(client: TestClient) -> None:
    paths = {
        getattr(route, "path", "")
        for route in client.app.routes  # type: ignore[attr-defined]
    }
    account_probes = {path for path in paths if "account" in path and "probe" in path}
    assert account_probes == set()


# --- 新接口语义：登录新建 / 指定原槽 ---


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
            "account_id": account_id or _new_slot(),
            "status": "pending",
        }

    monkeypatch.setattr(CodexAccountService, "start_login", fake_start)

    created = client.post(f"{PREFIX}/codex-accounts/login")
    assert created.status_code == 200, created.text
    assert calls[-1] == (None, True)

    slot = _new_slot()
    existing = client.post(f"{PREFIX}/codex-accounts/login", json={"account_id": slot})
    assert existing.status_code == 200, existing.text
    assert calls[-1] == (slot, False)


def test_codex_login_pending_is_isolated_per_account(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: CodexAccountService = _container(client).codex_account
    monkeypatch.setattr(codex_module.shutil, "which", lambda binary: binary)
    first_slot = _new_slot()
    second_slot = _new_slot()
    service._logins["login-a"] = CodexLoginSession(  # noqa: SLF001 - 直接验证 pending 隔离
        login_id="login-a",
        process=None,
        account_id=_new_slot(),
        target_account_id=first_slot,
        status="pending",
    )
    service._logins["login-b"] = CodexLoginSession(  # noqa: SLF001
        login_id="login-b",
        process=None,
        account_id=_new_slot(),
        target_account_id=second_slot,
        status="pending",
    )

    async def run() -> tuple[dict, dict, dict]:
        first = await service.start_login(first_slot)
        second = await service.start_login(second_slot)
        again = await service.start_login(first_slot)
        return first, second, again

    first, second, again = asyncio.run(run())
    assert first["login_id"] == "login-a"
    assert second["login_id"] == "login-b"
    # 同一槽进行中的登录返回同一会话，不会另开一条设备码。
    assert again["login_id"] == "login-a"


def test_claude_login_pending_is_isolated_per_account(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: ClaudeAccountService = _container(client).claude_account
    monkeypatch.setattr(claude_module.shutil, "which", lambda binary: binary)
    first_slot = _new_slot()
    second_slot = _new_slot()
    service._logins["login-a"] = ClaudeLoginSession(  # noqa: SLF001 - 直接验证 pending 隔离
        login_id="login-a",
        process=None,
        account_id=_new_slot(),
        target_account_id=first_slot,
        status="pending",
    )
    service._logins["login-b"] = ClaudeLoginSession(  # noqa: SLF001
        login_id="login-b",
        process=None,
        account_id=_new_slot(),
        target_account_id=second_slot,
        status="pending",
    )

    async def run() -> tuple[dict, dict]:
        first = await service.start_login(first_slot)
        second = await service.start_login(second_slot)
        return first, second

    first, second = asyncio.run(run())
    assert first["login_id"] == "login-a"
    assert second["login_id"] == "login-b"


# --- C.5：Run 注入时更新 .last_used ---


def test_run_injection_updates_last_used_for_both_account_types(
    client: TestClient, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    from flux.core.agent_runtime.claude_account import claude_account_env
    from flux.core.agent_runtime.runtimes.cli import CliRuntime

    container = _container(client)
    settings: Settings = container.settings

    codex = CodexAccountService(settings)
    codex_slot = _new_slot()
    _write_codex_auth(codex.account_home(codex_slot), "acc-codex")
    codex.set_primary(codex_slot)
    run_home = tmp_path / "run-codex-home"
    runtime = SimpleNamespace(_settings=settings, runtime_id="codex")
    CliRuntime._inject_account_auth(runtime, run_home)  # type: ignore[arg-type]
    assert (run_home / "auth.json").is_file()
    assert codex.last_used_at(codex_slot) is not None

    claude = ClaudeAccountService(settings)
    claude_slot = _new_slot()
    _write_claude_token(claude.account_home(claude_slot), CLAUDE_TOKEN)
    claude.set_primary(claude_slot)
    assert claude_account_env(settings) == {"CLAUDE_CODE_OAUTH_TOKEN": CLAUDE_TOKEN}
    assert claude.last_used_at(claude_slot) is not None


def test_codex_in_place_save_failure_preserves_original_and_primary(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: CodexAccountService = _container(client).codex_account
    original = _new_slot()
    original_auth = _write_codex_auth(
        service.account_home(original), "acc-same", access_token="old-token"
    )
    service._write_meta(original, provider_account_id="acc-same")  # noqa: SLF001
    service.set_primary(original)
    before = original_auth.read_bytes()
    staging = _new_slot()
    _write_codex_auth(service._staging_home(staging), "acc-same", access_token="new-token")  # noqa: SLF001
    session = _codex_session(staging)
    monkeypatch.setattr(
        service, "_overwrite_auth", lambda *args: (_ for _ in ()).throw(OSError("disk"))
    )
    monkeypatch.setattr(
        service,
        "_schedule_billing_snapshot",
        lambda: (_ for _ in ()).throw(AssertionError("must not schedule billing")),
    )

    service._settle(session, 0)  # noqa: SLF001

    assert session.status == "failed"
    assert "登录态保存失败" in session.message
    assert original_auth.read_bytes() == before
    assert service.primary_account_id() == original
    assert not service._staging_home(staging).exists()  # noqa: SLF001


def test_codex_new_account_archive_failure_is_not_success(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: CodexAccountService = _container(client).codex_account
    staging = _new_slot()
    _write_codex_auth(service._staging_home(staging), "acc-new")  # noqa: SLF001
    session = _codex_session(staging)
    monkeypatch.setattr(
        codex_module.shutil, "move", lambda *args: (_ for _ in ()).throw(OSError("disk"))
    )

    service._settle(session, 0)  # noqa: SLF001

    assert session.status == "failed"
    assert "登录态保存失败" in session.message
    assert service.primary_account_id() is None


def test_claude_target_save_failure_preserves_original_and_primary(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    service: ClaudeAccountService = _container(client).claude_account
    original = _new_slot()
    original_token = _write_claude_token(service.account_home(original))
    service.set_primary(original)
    before = original_token.read_bytes()
    staging = _new_slot()
    session = _claude_session(staging, target=original)
    monkeypatch.setattr(
        service, "_store_token", lambda *args: (_ for _ in ()).throw(OSError("disk"))
    )

    service._consume(session, CLAUDE_TOKEN)  # noqa: SLF001

    assert session.status == "failed"
    assert "订阅令牌保存失败" in session.message
    assert original_token.read_bytes() == before
    assert service.primary_account_id() == original
    assert not service._staging_home(staging).exists()  # noqa: SLF001


# --- 注入快照竞态 / 标记并发写 ---


def test_write_runtime_config_snapshot_survives_primary_switch_claude(tmp_path: Path) -> None:
    """注入后切换 primary，prepare 按 config_dir 取到的仍是注入时的账号。"""
    from types import SimpleNamespace

    from flux.core.agent_runtime.runtimes.cli import (
        CliRuntime,
        _recall_subscription_account,
    )

    settings = Settings(
        env="test",
        claude_account_home=str(tmp_path / "claude-account"),
        dsh_mcp_url="http://127.0.0.1:8000/mcp",
    )
    service = ClaudeAccountService(settings)
    first, second = _new_slot(), _new_slot()
    _write_claude_token(service.account_home(first), CLAUDE_TOKEN)
    _write_claude_token(service.account_home(second), "sk-ant-oat01-second-token-1234567890")
    service.set_primary(first)

    runtime = SimpleNamespace(
        runtime_id="claude-code", _settings=settings, _secure=lambda path: None
    )
    config_dir = tmp_path / "run"
    config_dir.mkdir()
    env = CliRuntime._write_runtime_config(runtime, config_dir, "tok", "run-1")  # type: ignore[arg-type]
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == CLAUDE_TOKEN

    service.set_primary(second)
    # 池化复用（pop=False）沿用快照；非池化取后清除
    assert _recall_subscription_account(runtime, config_dir, pop=False) == first
    assert _recall_subscription_account(runtime, config_dir, pop=True) == first
    assert _recall_subscription_account(runtime, config_dir, pop=True) == ""


def test_write_runtime_config_snapshot_survives_primary_switch_codex(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from flux.core.agent_runtime.codex_account import primary_codex_account_snapshot
    from flux.core.agent_runtime.runtimes.cli import (
        CliRuntime,
        _recall_subscription_account,
    )

    monkeypatch.setenv("FLUX_CODEX_USER_HOME", str(tmp_path / "user-codex"))
    settings = Settings(
        env="test",
        codex_account_home=str(tmp_path / "codex-account"),
        dsh_mcp_url="http://127.0.0.1:8000/mcp",
    )
    service = CodexAccountService(settings)
    first, second = _new_slot(), _new_slot()
    _write_codex_auth(service.account_home(first), "acc-first")
    _write_codex_auth(service.account_home(second), "acc-second")
    service.set_primary(first)
    assert primary_codex_account_snapshot(settings) == (first, service.account_home(first))

    runtime = SimpleNamespace(
        runtime_id="codex",
        _settings=settings,
        _secure=lambda path: None,
        _inject_account_auth=lambda home: CliRuntime._inject_account_auth(runtime, home),  # type: ignore[arg-type]
    )
    config_dir = tmp_path / "run"
    config_dir.mkdir()
    CliRuntime._write_runtime_config(runtime, config_dir, "tok", "run-1")  # type: ignore[arg-type]
    assert (config_dir / "codex-home" / "auth.json").is_file()
    assert service.last_used_at(first) is not None

    service.set_primary(second)
    assert _recall_subscription_account(runtime, config_dir, pop=False) == first
    assert service.last_used_at(second) is None


def test_channel_write_clears_subscription_snapshot(tmp_path: Path) -> None:
    """channel 非空不标记：切到密钥通道重写配置后旧快照必须清掉。"""
    from types import SimpleNamespace

    from flux.core.agent_runtime.runtimes.cli import (
        CliRuntime,
        _recall_subscription_account,
        _remember_subscription_account,
    )

    settings = Settings(
        env="test",
        claude_account_home=str(tmp_path / "claude-account"),
        dsh_mcp_url="http://127.0.0.1:8000/mcp",
    )
    runtime = SimpleNamespace(
        runtime_id="claude-code", _settings=settings, _secure=lambda path: None
    )
    config_dir = tmp_path / "run"
    config_dir.mkdir()
    _remember_subscription_account(runtime, config_dir, _new_slot())
    channel = SimpleNamespace(
        provider="anthropic",
        key_id="k1",
        api_key="sk-ant-api03-test",
        base_url="https://api.anthropic.com",
        anthropic_base_url="",
        label="test",
    )
    CliRuntime._write_runtime_config(  # type: ignore[arg-type]
        runtime, config_dir, "tok", "run-1", model="claude-sonnet-4-5", channel=channel
    )
    assert _recall_subscription_account(runtime, config_dir, pop=False) == ""


@pytest.mark.parametrize("module", [claude_module, codex_module])
def test_private_marker_concurrent_writes_do_not_collide(tmp_path: Path, module: object) -> None:
    """tmp 名带 uuid：并发写同一标记不报错、不留 tmp 残骸。"""
    from concurrent.futures import ThreadPoolExecutor

    write = module._write_private_marker  # type: ignore[attr-defined]  # noqa: SLF001
    target = tmp_path / "slot" / ".last_used"
    values = [f"{index}\n" for index in range(32)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda value: write(target, value), values))
    assert all(results)
    assert target.read_text(encoding="utf-8") in values
    assert list(target.parent.glob(".*.tmp")) == []


@pytest.mark.parametrize("module", [claude_module, codex_module])
def test_private_marker_retries_replace_permission_error(
    tmp_path: Path, module: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows 并发 replace 抛 PermissionError 时退避重试，而非直接失败。"""
    real_replace = module.os.replace  # type: ignore[attr-defined]
    attempts = {"count": 0}

    def flaky_replace(src: object, dst: object) -> None:
        attempts["count"] += 1
        if attempts["count"] <= 3:
            raise PermissionError(5, "Access is denied")
        real_replace(src, dst)

    monkeypatch.setattr(module.os, "replace", flaky_replace)  # type: ignore[attr-defined]
    target = tmp_path / "slot" / ".last_used"
    assert module._write_private_marker(target, "1\n") is True  # type: ignore[attr-defined]  # noqa: SLF001
    assert attempts["count"] == 4
    assert target.read_text(encoding="utf-8") == "1\n"


class _FakeProcess:
    terminated = False

    def terminate(self) -> None:
        self.terminated = True


@pytest.mark.parametrize("kind", ["codex", "claude"])
def test_legacy_pending_login_reused_shown_and_cancelled_without_primary(
    tmp_path: Path, kind: str
) -> None:
    if kind == "codex":
        service = CodexAccountService(
            Settings(env="test", codex_accounts_root=str(tmp_path / "codex"))
        )
        session = _codex_session(_new_slot())
    else:
        service = ClaudeAccountService(
            Settings(env="test", claude_accounts_root=str(tmp_path / "claude"))
        )
        session = _claude_session(_new_slot())
    session.legacy = True
    session.status = "pending"
    session.process = _FakeProcess()
    service._logins[session.login_id] = session  # noqa: SLF001

    # 旧 status（无主账号）能看到未绑定进行中登录；旧 start 复用同一会话。
    assert service.status()["pending_login"]["login_id"] == session.login_id
    reused = asyncio.run(service.start_login())
    assert reused["login_id"] == session.login_id

    # 旧 logout（无主账号）取消未绑定登录，迟到 settle 不复活。
    result = asyncio.run(service.logout())
    assert result["removed"] is False
    assert session.status == "cancelled"
    assert session.process.terminated is True
    service._settle(session, 0)  # noqa: SLF001
    assert session.status == "cancelled"


def test_claude_profile_logout_cancels_pending_login(tmp_path: Path) -> None:
    service = ClaudeAccountService(Settings(env="test"), home=tmp_path / "profile")
    _write_claude_token(service.home)
    session = _claude_session(_new_slot())
    session.status = "pending"
    session.process = _FakeProcess()
    service._logins[session.login_id] = session  # noqa: SLF001

    result = asyncio.run(service.logout())

    assert result["removed"] is True
    assert session.status == "cancelled"
    assert session.process.terminated is True
    service._settle(session, 0)  # noqa: SLF001
    assert session.status == "cancelled"
    assert not (service.home / "token").exists()


def test_claude_legacy_login_refreshes_primary_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = ClaudeAccountService(
        Settings(env="test", claude_accounts_root=str(tmp_path / "claude"))
    )
    primary = _new_slot()
    _write_claude_token(service.account_home(primary), "sk-ant-oat01-" + "a" * 32)
    service._write_primary_marker(primary)  # noqa: SLF001
    monkeypatch.setattr(claude_module.shutil, "which", lambda binary: binary)
    monkeypatch.setattr(
        ClaudeAccountService, "_spawn", lambda self, binary, staging: (_FakeProcess(), None, False)
    )
    monkeypatch.setattr(ClaudeAccountService, "_pump", lambda self, session: _noop())
    monkeypatch.setattr(ClaudeAccountService, "_enforce_deadline", lambda self, session: _noop())
    started = asyncio.run(service.start_login())
    session = service._logins[started["login_id"]]  # noqa: SLF001
    assert session.legacy is True
    assert session.target_account_id == primary
    new_token = "sk-ant-oat01-" + "b" * 32
    final_id, updated, _ = service._finalize_login(session, new_token)  # noqa: SLF001
    assert (final_id, updated) == (primary, True)
    assert service._account_ids() == [primary]  # noqa: SLF001
    assert service.primary_account_id() == primary
    assert (service.account_home(primary) / "token").read_text().strip() == new_token


async def _noop() -> None:
    return None
