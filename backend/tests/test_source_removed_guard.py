"""来源已移除（A）与 Run 鉴权失败被动标记（C.4）的入口级测试。"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.container import Container
from flux.core.agent_runtime.codex_account import CodexAccountService
from flux.core.agent_runtime.runtimes.base import RuntimeLaunch
from flux.core.agent_runtime.runtimes.cli import (
    CliRuntime,
    _looks_like_auth_failure,
    _looks_like_quota_failure,
)
from flux.core.agent_runtime.runtimes.service import TaskRunService
from flux.core.group.orchestrator import GroupOrchestrator
from flux.enums import DshRunStatus
from flux.errors import SourceUnavailableError

PREFIX = "/api/v1"


def _jwt(payload: dict) -> str:
    def seg(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{seg({'alg': 'none', 'typ': 'JWT'})}.{seg(payload)}.signature"


def _write_codex_auth(home: Path, provider_account_id: str = "acc") -> None:
    home.mkdir(parents=True, exist_ok=True)
    auth = {
        "tokens": {
            "id_token": _jwt(
                {
                    "email": "user@example.com",
                    "exp": 1893456000,
                    "https://api.openai.com/auth": {
                        "chatgpt_plan_type": "plus",
                        "chatgpt_account_id": provider_account_id,
                    },
                }
            ),
            "access_token": "secret-access",
            "refresh_token": "secret-refresh",
        }
    }
    (home / "auth.json").write_text(json.dumps(auth), encoding="utf-8")


def _source_removed_task(client: TestClient) -> tuple[dict, dict]:
    key = client.post(
        f"{PREFIX}/keys",
        json={
            "name": f"key-{uuid.uuid4().hex[:8]}",
            "provider": "deepseek",
            "api_key": "sk-test-source-removed",
            "models": ["deepseek-v4-pro"],
        },
    ).json()["data"]
    task = client.post(
        f"{PREFIX}/tasks",
        json={
            "description": "来源被删掉的对话",
            "model": "deepseek-v4-pro",
            "key_id": key["id"],
        },
    ).json()["data"]
    assert client.delete(f"{PREFIX}/keys/{key['id']}").status_code == 200
    reloaded = client.get(f"{PREFIX}/tasks/{task['id']}").json()["data"]
    assert reloaded["source_removed"] is True
    return key, reloaded


def _assert_source_removed(response, *, key_id: str) -> None:
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "source_removed"
    assert body["data"]["source_id"] == f"key:{key_id}"
    assert body["data"]["task_id"]
    assert "来源已被移除" in body["message"]


# --- A：每个入口都拒绝，且不调用任何 provider ---


def test_start_route_returns_422_without_starting_a_runtime(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, task = _source_removed_task(client)
    calls: list[str] = []

    async def fake_start(self: TaskRunService, *args: object, **kwargs: object):
        calls.append("start")

    monkeypatch.setattr(TaskRunService, "start", fake_start)

    response = client.post(f"{PREFIX}/tasks/{task['id']}/start", json={})
    _assert_source_removed(response, key_id=key["id"])
    assert calls == []


def test_continue_route_returns_422_without_starting_a_run(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, task = _source_removed_task(client)
    calls: list[str] = []

    async def fake_start(self: TaskRunService, *args: object, **kwargs: object):
        calls.append("start")

    monkeypatch.setattr(TaskRunService, "start", fake_start)

    response = client.post(f"{PREFIX}/tasks/{task['id']}/continue", json={"content": "接着做"})
    _assert_source_removed(response, key_id=key["id"])
    assert calls == []


def test_messages_route_returns_422_without_calling_the_assistant(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    key, task = _source_removed_task(client)
    container: Container = client.app.state.container
    calls: list[str] = []

    async def fake_respond(**kwargs: object):
        calls.append("respond")

    monkeypatch.setattr(container.assistant, "respond", fake_respond)
    before = client.get(f"{PREFIX}/tasks/{task['id']}/messages").json()["data"]

    response = client.post(f"{PREFIX}/tasks/{task['id']}/messages", json={"content": "再解释一下"})
    _assert_source_removed(response, key_id=key["id"])
    assert calls == []

    after = client.get(f"{PREFIX}/tasks/{task['id']}/messages").json()["data"]
    # 守卫在落用户消息之前：失败请求不留下半条对话。
    assert len(after) == len(before)


def test_task_run_service_start_raises_422(client: TestClient) -> None:
    _, task_payload = _source_removed_task(client)
    container: Container = client.app.state.container

    async def run() -> None:
        task = await container.task_repo.get(uuid.UUID(task_payload["id"]))
        service = TaskRunService(container)
        await service.start(task)

    with pytest.raises(SourceUnavailableError) as excinfo:
        asyncio.run(run())
    assert excinfo.value.code == "source_removed"
    assert excinfo.value.http_status == 422


def test_channel_for_task_raises_422(client: TestClient) -> None:
    key, task_payload = _source_removed_task(client)
    container: Container = client.app.state.container

    async def run() -> None:
        task = await container.task_repo.get(uuid.UUID(task_payload["id"]))
        await container.key_vault.channel_for_task(task)

    with pytest.raises(SourceUnavailableError) as excinfo:
        asyncio.run(run())
    assert excinfo.value.code == "source_removed"
    assert excinfo.value.http_status == 422
    assert excinfo.value.details["source_id"] == f"key:{key['id']}"


class _CountingRouter:
    def __init__(self) -> None:
        self.calls = 0

    async def chat(self, messages: object, **kwargs: object):
        self.calls += 1
        raise AssertionError("来源已移除时不得调用路由器")


class _CountingVault:
    def __init__(self) -> None:
        self.calls = 0

    async def channel_for_task(self, task: object):
        self.calls += 1
        return None


@pytest.mark.parametrize("api_key_id", [None, uuid.uuid4()])
def test_group_chat_rejects_source_removed_even_without_key(api_key_id) -> None:
    router = _CountingRouter()
    vault = _CountingVault()
    orchestrator = GroupOrchestrator(
        repo=None,  # type: ignore[arg-type]
        tasks=None,  # type: ignore[arg-type]
        router=router,  # type: ignore[arg-type]
        key_vault=vault,  # type: ignore[arg-type]
    )
    bot = SimpleNamespace(
        id=uuid.uuid4(),
        source_removed=True,
        removed_source_id="key:removed",
        api_key_id=api_key_id,
        model="deepseek-v4-pro",
    )

    with pytest.raises(SourceUnavailableError) as excinfo:
        asyncio.run(orchestrator._chat(bot, []))  # noqa: SLF001

    assert excinfo.value.code == "source_removed"
    assert excinfo.value.details["source_id"] == "key:removed"
    # 无论 api_key_id 是否为空，都不得回落 router.chat / 取密钥通道。
    assert router.calls == 0
    assert vault.calls == 0


# --- C.4(b)：Run 鉴权失败被动标记 ---


class _FakeSupervisor:
    async def finish(self, run_id, status, **kwargs):  # type: ignore[no-untyped-def]
        return status

    async def record_metrics(self, run_id, metrics):  # type: ignore[no-untyped-def]
        return None

    def release(self, run_id):  # type: ignore[no-untyped-def]
        return None

    def is_settled(self, run_id):  # type: ignore[no-untyped-def]
        return False


def _runtime(container: Container) -> CliRuntime:
    return CliRuntime(
        runtime_id="codex",
        adapter=SimpleNamespace(),
        settings=container.settings,
        supervisor=_FakeSupervisor(),  # type: ignore[arg-type]
        container=container,
    )


def _finalize(container: Container, account_id: str, reason: str) -> None:
    runtime = _runtime(container)
    run_id = uuid.uuid4().hex
    runtime._fail_reasons[run_id] = reason  # noqa: SLF001
    launch = RuntimeLaunch(
        runtime_id="codex",
        run_id=run_id,
        instruction="",
        channel=None,
        subscription_account_id=account_id,
        model="gpt-5-codex",
    )

    async def run() -> None:
        await runtime._finalize(  # noqa: SLF001
            launch, DshRunStatus.FAILED, 1, "", asyncio.Queue()
        )

    asyncio.run(run())


def test_run_auth_error_marks_account_and_catalog_shows_auth_expired(
    client: TestClient,
) -> None:
    container: Container = client.app.state.container
    settings: Settings = container.settings
    service = CodexAccountService(settings)
    slot = str(uuid.uuid4())
    _write_codex_auth(service.account_home(slot))
    service.set_primary(slot)

    _finalize(container, slot, "401 Unauthorized: invalid api key")

    status = client.get(f"{PREFIX}/codex-accounts/{slot}").json()["data"]
    assert status["auth_expired"] is True

    catalog = client.get(f"{PREFIX}/execution/catalog", params={"agent": "codex"}).json()["data"]
    source = next(
        item for item in catalog["agents"][0]["sources"] if item["source_id"] == f"account:{slot}"
    )
    assert source["status"] == "auth_expired"
    assert source["selectable"] is False
    assert source["unavailable_reason"] == "auth_expired"


@pytest.mark.parametrize(
    "reason",
    [
        "usage limit exceeded for this subscription",
        "quota exceeded, please top up 额度不足",
        "Connection timed out while contacting upstream",
    ],
)
def test_quota_and_network_errors_do_not_mark_auth_expired(client: TestClient, reason: str) -> None:
    container: Container = client.app.state.container
    service = CodexAccountService(container.settings)
    slot = str(uuid.uuid4())
    _write_codex_auth(service.account_home(slot))

    _finalize(container, slot, reason)

    assert service.is_auth_expired(slot) is False


# --- C.4(c)：判定收紧——普通日志行不得误伤订阅账号 ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # 真阳性：明确鉴权错误必须命中（真实 CLI 形态优先）。
        (
            'API Error: 401 {"type":"error","error":{"type":"authentication_error",'
            '"message":"Invalid authentication credentials"}}',
            True,
        ),
        ("unexpected status 401 Unauthorized: ...", True),
        ("401 Unauthorized: invalid api key", True),
        ("Invalid authentication credentials", True),
        ("HTTP 401", True),
        ("status 401", True),
        ("status code 401", True),
        ("status: 401", True),
        ('{"status":401,"error":"auth"}', True),
        ("code: 401", True),
        ('{"code":401}', True),
        ("status_code: 401", True),
        # 401 带 HTTP 版本号形态也算明确状态码上下文。
        ("HTTP/1.1 401", True),
        ("HTTP/2 401", True),
        ("HTTP/1.0 401", True),
        ("authentication failed for user", True),
        ("authentication error, please re-login", True),
        ("authentication failure detected", True),
        ("authentication required to continue", True),
        ("oauth token expired", True),
        ("oauth token refresh failed", True),
        ("invalid oauth token", True),
        ("oauth token was revoked", True),
        # 否定语义只否决对应失败词，不否决整行：这里靠 unauthorized 命中。
        ("oauth token not expired; unauthorized", True),
        ("oauth token not expired but refresh failed", True),
        ("not logged in", True),
        ("login required", True),
        ("invalid_grant", True),
        ("token expired", True),
        ("token has expired", True),
        ("Unauthorized", True),
        # 误伤场景：裸 401 / 裸 authentication / 裸 oauth token 一律不命中。
        ("processed 401 files in this batch", False),
        ("build took 401ms", False),
        ("listening on port 40123", False),
        ("failed at line 401 of the script", False),
        ("401", False),
        ("error 401ms timeout", False),
        # 裸 error 旁的 401 不再是状态码上下文；HTTP/版本号后的 401 仍须是独立数字。
        ("error 401 returned by gateway", False),
        ("error 401 files failed", False),
        ("error: 401 files failed", False),
        ("code 401 files failed", False),
        ("exit code 401", False),
        ("HTTP/1.1 40123", False),
        ("status 401ms", False),
        ("authentication succeeded", False),
        ("authentication successful", False),
        ("authentication module loaded", False),
        ("authentication enabled", False),
        ("oauth token refreshed successfully", False),
        # 否定语义的 oauth/token 失败词不算鉴权失效。
        ("oauth token not expired", False),
        ("oauth token is not expired", False),
        ("oauth token not invalid", False),
        ("oauth token is not invalid", False),
        ("token not expired", False),
        ("oauth token has not expired", False),
        ("oauth token hasn't expired", False),
        ("oauth token not revoked", False),
        ("oauth token has not been revoked", False),
        ("oauth token has not been expired", False),
        ("oauth token hasn't been revoked", False),
        ("oauth token never been revoked", False),
        ("oauth token not yet been revoked", False),
        ("oauth token is not revoked", False),
        ("not invalid oauth token", False),
        ("oauth token refresh not failed", False),
        # 被否定的 authentication 强短语不算，但只抹除该短语、不否决整行。
        ("no authentication error occurred", False),
        ("no authentication failure", False),
        ("not an authentication error", False),
        ("oauth token has not been revoked; unauthorized", True),
        ("no authentication error occurred but token expired", True),
        ("no authentication errors", False),
        ("0 authentication errors", False),
        ("3 authentication errors", True),
        ("without authentication error", False),
        ("authentication error: none", False),
        ("authentication_error: false", False),
        ('{"type":"authentication_error"}', True),
        ("token expired: false", False),
        ("token expired: true", True),
        ("oauth token expired: false", False),
        ("token expired: false; unauthorized", True),
        ("authentication error: none; token expired", True),
        ("tokens aren't appear expired", False),
        ("oauth tokens aren't appear expired", False),
        ("token doesn't appear expired", False),
        ("oauth token doesn't appear expired", False),
        ("not expired or revoked", False),
        ("token not expired or revoked", False),
        ("oauth token not expired or revoked", False),
        ("no authentication errors; authentication error: invalid credentials", True),
        ("without authentication error; token expired", True),
        ("unauthorized req_429abc", True),
        # 额度 / 网络类既有语义保持不变：绝不因鉴权判定被标记。
        ("usage limit exceeded for this subscription", False),
        ("quota exceeded 额度不足", False),
        ("Connection timed out while contacting upstream", False),
        ("", False),
    ],
)
def test_auth_failure_detection_requires_auth_context(text: str, expected: bool) -> None:
    assert _looks_like_auth_failure(text, "codex") is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("HTTP 429", True),
        ("HTTP/1.1 429", True),
        ("status 429", True),
        ("status code 429", True),
        ('{"status":429}', True),
        ("code: 429", True),
        ("429 Too Many Requests", True),
        ("too many requests", True),
        ("rate limit exceeded", True),
        ("quota exhausted", True),
        ("usage limit reached", True),
        ("req_429abc", False),
        ("request id req-429-abc", False),
        ("processed 429 files", False),
        ("429ms", False),
        ("port 42901", False),
        ("429", False),
    ],
)
def test_quota_failure_detection_requires_429_status_context(text: str, expected: bool) -> None:
    assert _looks_like_quota_failure(text) is expected


@pytest.mark.parametrize(
    "reason",
    [
        # 本轮因超时/网络失败，只是日志里恰好出现 "401" 字样：不能标 auth_expired。
        "codex CLI exited unexpectedly after processing 401 files (network timeout)",
        # 失败原因无关鉴权，只是某行日志提到 authentication 成功态：不能标 auth_expired。
        "run failed after tool took 401ms; authentication module loaded ok, connection reset",
    ],
)
def test_benign_log_lines_do_not_mark_auth_expired(client: TestClient, reason: str) -> None:
    container: Container = client.app.state.container
    service = CodexAccountService(container.settings)
    slot = str(uuid.uuid4())
    _write_codex_auth(service.account_home(slot))

    _finalize(container, slot, reason)

    assert service.is_auth_expired(slot) is False


@pytest.mark.parametrize(
    "line",
    [
        b"processed 401 files in this batch\n",
        b"authentication module loaded\n",
        b"oauth token refreshed successfully\n",
        b"HTTP/1.1 401\n",
        b"status 401\n",
        b"INFO HTTP/1.1 401\n",
        b"DEBUG unexpected status 401 Unauthorized\n",
        b"WARN status 401 authentication error\n",
        b"processed 401 files\n",
        b"status 401 took 401ms\n",
        b"status 401 returned 401 bytes\n",
        b"status 401 for 401 items\n",
    ],
)
def test_drain_stderr_benign_lines_do_not_flag_auth(client: TestClient, line: bytes) -> None:
    container: Container = client.app.state.container
    runtime = _runtime(container)
    run_id = uuid.uuid4().hex
    launch = RuntimeLaunch(
        runtime_id="codex",
        run_id=run_id,
        instruction="",
        channel=None,
        subscription_account_id=str(uuid.uuid4()),
        model="gpt-5-codex",
    )
    process = SimpleNamespace(popen=SimpleNamespace(stderr=iter([line])), pgid=0)

    loop = asyncio.new_event_loop()
    try:
        runtime._drain_stderr(launch, process, loop)  # noqa: SLF001
    finally:
        loop.close()

    assert run_id not in runtime._auth_failed_runs  # noqa: SLF001


@pytest.mark.parametrize(
    "line",
    [
        b'API Error: 401 {"error":{"type":"authentication_error"}}\n',
        b"unexpected status 401 Unauthorized\n",
    ],
)
def test_drain_stderr_auth_line_flags_auth(client: TestClient, line: bytes) -> None:
    container: Container = client.app.state.container
    runtime = _runtime(container)
    run_id = uuid.uuid4().hex
    launch = RuntimeLaunch(
        runtime_id="codex",
        run_id=run_id,
        instruction="",
        channel=None,
        subscription_account_id=str(uuid.uuid4()),
        model="gpt-5-codex",
    )
    process = SimpleNamespace(popen=SimpleNamespace(stderr=iter([line])), pgid=0)

    loop = asyncio.new_event_loop()
    try:
        runtime._drain_stderr(launch, process, loop)  # noqa: SLF001
    finally:
        loop.close()

    assert run_id in runtime._auth_failed_runs  # noqa: SLF001


def test_auth_expired_marker_cleared_after_successful_relogin(client: TestClient) -> None:
    container: Container = client.app.state.container
    service = CodexAccountService(container.settings)
    slot = str(uuid.uuid4())
    _write_codex_auth(service.account_home(slot))
    service.mark_auth_expired(slot)
    assert service.is_auth_expired(slot) is True

    staging = str(uuid.uuid4())
    _write_codex_auth(service._staging_home(staging), "acc")  # noqa: SLF001
    session = SimpleNamespace(
        login_id="login",
        status="starting",
        account_id=staging,
        target_account_id=slot,
        final_account_id="",
        updated=False,
        message="",
        output="",
        ready=asyncio.Event(),
        process=None,
        watchdog=None,
    )
    service._settle(session, 0)  # noqa: SLF001

    assert session.updated is True
    assert service.is_auth_expired(slot) is False


# --- D.5：第一次运行即探测（unprobed 密钥） ---


def _create_key(client: TestClient, name: str = "首次探测") -> dict:
    return client.post(
        f"{PREFIX}/keys",
        json={
            "name": name,
            "provider": "deepseek",
            "api_key": "sk-test-first-run",
            "models": ["deepseek-v4-pro"],
        },
    ).json()["data"]


def _launch_for_key(container: Container, key_id: str, generation: int) -> RuntimeLaunch:
    from flux.core.agent_runtime.runtimes.base import ModelChannel

    channel = ModelChannel(
        provider="deepseek",
        base_url="https://api.deepseek.com",
        api_key="sk-test-first-run",
        key_id=key_id,
    )
    return RuntimeLaunch(
        runtime_id="codex",
        run_id=uuid.uuid4().hex,
        instruction="",
        channel=channel,
        key_generation=generation,
        model="deepseek-v4-pro",
    )


def _record_probe(container: Container, launch: RuntimeLaunch, status: DshRunStatus) -> None:
    runtime = _runtime(container)

    async def run() -> None:
        await runtime._record_run_probe(  # noqa: SLF001
            launch, status, auth_failed=status is DshRunStatus.FAILED, quota_failed=False
        )

    asyncio.run(run())


def test_first_successful_run_writes_last_probe_for_unprobed_key(client: TestClient) -> None:
    container: Container = client.app.state.container
    key = _create_key(client)
    assert key["last_probe"] is None

    _record_probe(container, _launch_for_key(container, key["id"], 0), DshRunStatus.COMPLETED)

    listed = next(
        item for item in client.get(f"{PREFIX}/keys").json()["data"] if item["id"] == key["id"]
    )
    assert listed["last_probe"]["ok"] is True
    assert listed["last_probe"]["error_code"] is None
    assert listed["last_probe"]["latency_ms"] is None
    assert listed["last_probe"]["model"] == "deepseek-v4-pro"
    assert listed["last_probe"]["checked_at"]


def test_first_run_probe_discarded_when_config_changed_mid_run(client: TestClient) -> None:
    container: Container = client.app.state.container
    key = _create_key(client, "运行中改配置")
    # 模拟 Run 启动后、结束前配置被改：generation 已经 +1。
    patched = client.patch(f"{PREFIX}/keys/{key['id']}", json={"models": ["deepseek-v4-pro"]})
    assert patched.json()["data"]["probe_generation"] == 1

    _record_probe(container, _launch_for_key(container, key["id"], 0), DshRunStatus.COMPLETED)

    listed = next(
        item for item in client.get(f"{PREFIX}/keys").json()["data"] if item["id"] == key["id"]
    )
    assert listed["last_probe"] is None


def test_first_run_auth_failure_writes_failed_probe(client: TestClient) -> None:
    container: Container = client.app.state.container
    key = _create_key(client, "首次鉴权失败")

    _record_probe(container, _launch_for_key(container, key["id"], 0), DshRunStatus.FAILED)

    listed = next(
        item for item in client.get(f"{PREFIX}/keys").json()["data"] if item["id"] == key["id"]
    )
    assert listed["last_probe"]["ok"] is False
    assert listed["last_probe"]["error_code"] == "provider_auth_error"


def test_unprobed_key_can_still_resolve_a_channel(client: TestClient) -> None:
    container: Container = client.app.state.container
    key = _create_key(client, "未探测也可用")
    task = client.post(
        f"{PREFIX}/tasks",
        json={"description": "未探测密钥", "model": "deepseek-v4-pro", "key_id": key["id"]},
    ).json()["data"]

    async def run() -> object:
        row = await container.task_repo.get(uuid.UUID(task["id"]))
        return await container.key_vault.channel_for_task(row)

    channel = asyncio.run(run())
    assert channel is not None
    assert channel.key_id == key["id"]
