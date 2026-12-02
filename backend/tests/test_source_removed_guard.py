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
from flux.core.agent_runtime.runtimes.cli import CliRuntime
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
