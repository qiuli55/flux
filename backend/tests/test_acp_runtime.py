from __future__ import annotations

import asyncio
import json
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from flux.core.agent_runtime.adapters.acp import ACP_COMMANDS, AcpAdapter
from flux.core.agent_runtime.manager import AgentSpec
from flux.core.agent_runtime.runtimes.acp import ACP_PLAN_MODES
from flux.core.agent_runtime.runtimes.base import ModelChannel
from flux.core.agent_runtime.runtimes.cli import build_cli_runtime
from flux.enums import AgentRole, DshRunStatus
from flux.errors import ConflictError

STUB = """
import json
import sys

def write(frame):
    print(json.dumps({"jsonrpc": "2.0", **frame}, ensure_ascii=False), flush=True)

session = "native-session"
mode = sys.argv[1]

for line in sys.stdin:
    frame = json.loads(line)
    method = frame.get("method")
    if method == "initialize":
        assert not frame["params"]["clientCapabilities"]
        result = {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}
    elif method in ("session/new", "session/load"):
        assert frame["params"]["mcpServers"] == []
        if method == "session/load":
            assert frame["params"]["sessionId"] == session
        result = {
            "sessionId": session,
            "configOptions": [{
                "category": "mode", "id": "mode", "options": [{"value": mode}],
            }],
        }
    elif method == "session/set_config_option":
        assert frame["params"]["value"] == mode
        result = {}
    elif method == "session/prompt":
        assert "Review the sample" in frame["params"]["prompt"][0]["text"]
        write({"id": 90, "method": "session/request_permission", "params": {"sessionId": session}})
        permission = json.loads(sys.stdin.readline())
        assert permission["result"]["outcome"]["outcome"] == "cancelled"
        for text in ("Flux", " works"):
            write({"method": "session/update", "params": {"sessionId": session, "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text},
            }}})
        result = {"stopReason": "end_turn"}
    else:
        raise RuntimeError(method)
    write({"id": frame["id"], "result": result})
"""


@pytest.mark.parametrize("name", tuple(ACP_COMMANDS))
async def test_acp_runtime_streams_and_resumes_read_only(
    name: str, tmp_path: Path, container, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = AcpAdapter(name)
    stub = tmp_path / "agent.py"
    stub.write_text(STUB, encoding="utf-8")
    spawn = adapter.start
    chosen = ACP_PLAN_MODES[name][0]
    monkeypatch.setattr(
        adapter,
        "start",
        lambda argv, **kw: spawn((sys.executable, str(stub), chosen), **kw),
    )
    monkeypatch.setenv("FLUX_CLOUD_SECRET_KEY", "secret-must-stay-on-worker")
    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path))
    monkeypatch.setattr(container.settings, "workspace_root", str(tmp_path))
    runtime = build_cli_runtime(
        runtime_id=name,
        adapters=[adapter],
        settings=container.settings,
        supervisor=container.dsh.supervisor,
        bus=container.bus,
        container=container,
    )
    agent = await container.agents.create(
        AgentSpec(name=name, role=AgentRole.DEVELOPER, runtime=name)
    )
    task = SimpleNamespace(id=uuid.uuid4(), permission_mode="normal")
    with pytest.raises(ConflictError):
        await runtime.prepare(task=task, agent=agent, run_id="denied", instruction="write")
    task.permission_mode = "plan"

    for number in range(2):
        launch = await runtime.prepare(
            task=task,
            agent=agent,
            run_id=f"{name}-{number}",
            instruction="Review the sample",
        )
        assert "FLUX_CLOUD_SECRET_KEY" not in launch.env
        assert launch.argv[1:] == ACP_COMMANDS[name][1]
        assert launch.model == ""
        result = await runtime.start(launch)

        async def collect(process):
            return [event async for event in runtime.events(process)]

        events = await asyncio.wait_for(collect(result), timeout=10)
        assert "".join(evt.data["text"] for evt in events if evt.type == "message") == "Flux works"
        assert (
            await container.runtime_sessions.get(str(task.id), f"v2:{name}", agent.id_str)
            == "native-session"
        )
        assert result.handle.popen.poll() is not None
        row = await container.dsh.supervisor.repository.get(launch.run_id)
        assert row.status == DshRunStatus.COMPLETED.value


VAULT_STUB = """
import json
import os
import sys

runtime, mode = sys.argv[1:3]
assert "GITHUB_TOKEN" not in os.environ
assert "GOOGLE_APPLICATION_CREDENTIALS" not in os.environ
assert "FLUX_CLOUD_SECRET_KEY" not in os.environ
if runtime == "copilot":
    assert os.environ["COPILOT_OFFLINE"] == "true"
    assert os.environ["COPILOT_PROVIDER_API_KEY"] == "sample-vault-key"
    assert os.environ["COPILOT_PROVIDER_BASE_URL"] == "https://api.example.test"
    assert os.environ["COPILOT_PROVIDER_WIRE_API"] == "responses"
    model = os.environ["COPILOT_MODEL"]
else:
    assert os.environ["GEMINI_API_KEY"] == "sample-vault-key"
    assert os.environ["GOOGLE_GEMINI_BASE_URL"] == "https://api.example.test"
    model = "gemini-api://api.example.test/models/test-model"

for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    params = request["params"]
    if method == "initialize":
        result = {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}
    elif method == "session/new":
        result = {"sessionId": "vault-session", "configOptions": [
            {"id": "mode", "category": "mode", "options": [{"value": mode}]},
            {"id": "model", "category": "model", "currentValue": "previous-model",
             "options": [{"group": "Vault", "options": [{"value": model}]}]},
        ]}
    elif method == "session/set_config_option":
        assert params["value"] == (model if params["configId"] == "model" else mode)
        result = {}
    elif method == "session/prompt":
        result = {"stopReason": "end_turn"}
    else:
        raise RuntimeError(method)
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
"""


@pytest.mark.parametrize(("name", "provider"), [("antigravity", "gemini"), ("copilot", "openai")])
async def test_acp_vault_channel_keeps_native_session_and_credentials_isolated(
    name: str,
    provider: str,
    tmp_path: Path,
    container,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = AcpAdapter(name)
    stub = tmp_path / "vault_agent.py"
    stub.write_text(VAULT_STUB, encoding="utf-8")
    spawn = adapter.start
    chosen = ACP_PLAN_MODES[name][0]
    monkeypatch.setattr(
        adapter, "start", lambda argv, **kw: spawn((sys.executable, str(stub), name, chosen), **kw)
    )
    monkeypatch.setenv("GITHUB_TOKEN", "native-github")
    monkeypatch.setenv("GEMINI_API_KEY", "native-gemini")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/native/google/credentials.json")
    monkeypatch.setenv("FLUX_CLOUD_SECRET_KEY", "server-secret")
    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path))
    monkeypatch.setattr(container.settings, "workspace_root", str(tmp_path))
    runtime = build_cli_runtime(
        runtime_id=name,
        adapters=[adapter],
        settings=container.settings,
        supervisor=container.dsh.supervisor,
        bus=container.bus,
        container=container,
    )
    agent = await container.agents.create(
        AgentSpec(name=name, role=AgentRole.DEVELOPER, runtime=name)
    )
    task = SimpleNamespace(id=uuid.uuid4(), permission_mode="plan", model="test-model")
    channel = ModelChannel(
        provider=provider,
        base_url="https://api.example.test",
        api_key="sample-vault-key",
        wire_api="responses",
    )
    await container.runtime_sessions.set(task.id, f"v2:{name}", "old-account-session", agent.id_str)
    launch = await runtime.prepare(
        task=task, agent=agent, run_id=f"vault-{name}", instruction="Review", channel=channel
    )
    assert launch.run_dir is not None
    # Windows 日志里 HOME 可能不存在（只有 USERPROFILE），按平台取隔离目录变量
    isolated_home = launch.env.get("HOME") or launch.env.get("USERPROFILE")
    assert isolated_home is not None
    assert Path(isolated_home).parent == launch.run_dir
    for path in launch.run_dir.rglob("settings.json"):
        content = path.read_text(encoding="utf-8")
        assert channel.api_key not in content
        assert json.loads(content)["modelProvider"] == "gemini"
    process = await runtime.start(launch)

    async def collect() -> None:
        async for _ in runtime.events(process):
            pass

    await asyncio.wait_for(collect(), timeout=10)
    row = await container.dsh.supervisor.repository.get(launch.run_id)
    assert row.status == DshRunStatus.COMPLETED.value
    native_session = await container.runtime_sessions.get(task.id, f"v2:{name}", agent.id_str)
    assert native_session == "old-account-session"

    task.model = ""
    native = await runtime.prepare(
        task=task, agent=agent, run_id=f"native-{name}", instruction="Next"
    )
    assert "COPILOT_PROVIDER_API_KEY" not in native.env
    # 原生会话不应复用隔离 home：两个变量都取到再比，Windows 上 HOME 可能不存在
    native_home = native.env.get("HOME") or native.env.get("USERPROFILE")
    launch_home = launch.env.get("HOME") or launch.env.get("USERPROFILE")
    assert native_home != launch_home
    if name == "copilot":
        assert native.env["GITHUB_TOKEN"] == "native-github"
    else:
        assert native.env["GEMINI_API_KEY"] == "native-gemini"
