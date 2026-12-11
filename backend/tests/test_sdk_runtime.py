from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
import uuid
from types import SimpleNamespace

import pytest

from flux.core.agent_runtime.platforms import is_group_alive
from flux.core.agent_runtime.runtimes import sdk
from flux.core.agent_runtime.runtimes.base import ModelChannel
from flux.core.permissions.capabilities import supported_permission_modes
from flux.errors import ConflictError


def test_sdk_mode_projects_only_enforceable_permissions():
    for rt in ("opencode", "codex", "claude-code", "antigravity", "cursor", "copilot"):
        assert {"plan", "normal", "full", "unattended"} <= supported_permission_modes(
            rt, sdk_only=True
        )
    assert supported_permission_modes("kiro", sdk_only=True) == frozenset()
    assert not supported_permission_modes("kiro", sdk_only=True)
    assert "normal" in supported_permission_modes("dsh", sdk_only=True)
    assert "normal" in supported_permission_modes("opencode")


async def test_unavailable_sdk_has_no_cli_fallback(container):
    container.settings.agent_sdk_only = True
    with pytest.raises(ConflictError, match="官方 SDK"):
        await container.task_run_service.require_ready("kiro")
    assert isinstance(container.task_run_service._runtime("kiro"), sdk.SdkRuntime)


async def test_cursor_sdk_rejects_vault_before_preparing_worker(container):
    runtime = sdk.SdkRuntime("cursor", container)
    with pytest.raises(ConflictError) as exc:
        await runtime.prepare(
            task=SimpleNamespace(permission_mode="plan"),
            agent=SimpleNamespace(id_str="fixture"),
            run_id="cursor-invalid-route",
            instruction="Plan",
            channel=ModelChannel("openai", "https://example.test/v1", "fixture-key"),
        )
    assert exc.value.code == "sdk_channel_unsupported"


async def test_sdk_runtime_isolates_credentials_streams_and_preserves_terminal_state(
    container,
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path))
    monkeypatch.setattr(container.settings, "dsh_workspace", str(tmp_path))
    monkeypatch.setenv("FLUX_CLOUD_SECRET_KEY", "cloud-secret-should-stay-private")
    provider = sdk.SdkProvider("stub", "stub", "1")
    monkeypatch.setattr(sdk, "require_sdk", lambda _name: provider)
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json,os,sys\n"
        "raw=json.loads(sys.stdin.readline())\n"
        "request=raw['data'] if raw.get('type')=='start' else raw\n"
        "assert 'FLUX_CLOUD_SECRET_KEY' not in os.environ\n"
        "assert request['channel']['api_key']=='short_canary'\n"
        "for text in ['答复 short_', 'canary 结束']:\n"
        " print(json.dumps({'type':'message','data':{'delta':text}}),flush=True)\n"
        "print(json.dumps({'type':'result','data':{'text':'答复 short_canary 结束',"
        "'session_id':'test-session'}}),flush=True)\n",
        encoding="utf-8",
    )
    original = asyncio.create_subprocess_exec

    async def launch(_python, *_args, **kwargs):
        return await original(sys.executable, str(worker), **kwargs)

    monkeypatch.setattr(sdk.asyncio, "create_subprocess_exec", launch)
    runtime = sdk.SdkRuntime("codex", container)
    task = await container.task_repo.create(
        task_id=uuid.uuid4(), description="SDK fixture", priority=0, project_id=None, agent_id=None
    )
    task = SimpleNamespace(
        id=task.id, permission_mode="plan", model="test-model", workspace_root=str(tmp_path)
    )
    agent = SimpleNamespace(id_str="fixture")
    launch_data = await runtime.prepare(
        task=task,
        agent=agent,
        run_id="sdk-fixture",
        instruction="Test",
        channel=ModelChannel("openai", "https://example.test/v1", "short_canary"),
    )
    process = await runtime.start(launch_data)
    messages = [event.data["text"] async for event in runtime.events(process)]
    assert "short_canary" not in "".join(messages)
    assert "答复" in "".join(messages)
    assert "结束" in "".join(messages)
    row = await container.dsh.supervisor.repository.get(process.run_id)
    assert row is not None and row.status == "completed"
    other = sdk.replace(
        launch_data, channel=ModelChannel("openai", "https://example.test/v1", "new_key")
    )
    assert sdk._state_directory(tmp_path, launch_data, provider) != sdk._state_directory(
        tmp_path, other, provider
    )


async def test_error_packet_finishes_run_without_waiting_for_worker_exit(
    container, monkeypatch, tmp_path
):
    """worker 报错后若迟迟不退出（历史 bug：stdin 读线程卡住解释器收尾），Run 也必须立刻失败。"""
    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path))
    monkeypatch.setattr(container.settings, "dsh_workspace", str(tmp_path))
    provider = sdk.SdkProvider("stub", "stub", "1")
    monkeypatch.setattr(sdk, "require_sdk", lambda _name: provider)
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json,sys,time\n"
        "json.loads(sys.stdin.readline())\n"
        "print(json.dumps({'type':'error','data':{'message':'上游 401：密钥无效'}}),flush=True)\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )
    original = asyncio.create_subprocess_exec

    async def launch(_python, *_args, **kwargs):
        return await original(sys.executable, str(worker), **kwargs)

    monkeypatch.setattr(sdk.asyncio, "create_subprocess_exec", launch)
    runtime = sdk.SdkRuntime("codex", container)
    task = await container.task_repo.create(
        task_id=uuid.uuid4(), description="SDK fixture", priority=0, project_id=None, agent_id=None
    )
    task = SimpleNamespace(
        id=task.id, permission_mode="plan", model="test-model", workspace_root=str(tmp_path)
    )
    launch_data = await runtime.prepare(
        task=task,
        agent=SimpleNamespace(id_str="fixture"),
        run_id="sdk-error",
        instruction="Test",
        channel=ModelChannel("openai", "https://example.test/v1", "canary"),
    )
    started = time.monotonic()
    process = await runtime.start(launch_data)
    assert [event async for event in runtime.events(process)] == []
    assert time.monotonic() - started < 15
    row = await container.dsh.supervisor.repository.get(process.run_id)
    assert row is not None and row.status == "failed"
    assert row.timeout_kind is None
    assert "401" in (row.error or "")
    assert not is_group_alive(process.pid)


async def test_result_packet_finishes_run_without_waiting_for_worker_exit(
    container, monkeypatch, tmp_path
):
    """result 同样是终态包：worker 发完结果后不退出也不能拖住 Run。"""
    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path))
    monkeypatch.setattr(container.settings, "dsh_workspace", str(tmp_path))
    provider = sdk.SdkProvider("stub", "stub", "1")
    monkeypatch.setattr(sdk, "require_sdk", lambda _name: provider)
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json,sys,time\n"
        "json.loads(sys.stdin.readline())\n"
        "print(json.dumps({'type':'result','data':{'text':'done',"
        "'session_id':'result-session'}}),flush=True)\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )
    original = asyncio.create_subprocess_exec

    async def launch(_python, *_args, **kwargs):
        return await original(sys.executable, str(worker), **kwargs)

    monkeypatch.setattr(sdk.asyncio, "create_subprocess_exec", launch)
    runtime = sdk.SdkRuntime("codex", container)
    task = await container.task_repo.create(
        task_id=uuid.uuid4(), description="SDK fixture", priority=0, project_id=None, agent_id=None
    )
    task = SimpleNamespace(
        id=task.id, permission_mode="plan", model="test-model", workspace_root=str(tmp_path)
    )
    launch_data = await runtime.prepare(
        task=task,
        agent=SimpleNamespace(id_str="fixture"),
        run_id="sdk-result",
        instruction="Test",
        channel=ModelChannel("openai", "https://example.test/v1", "canary"),
    )
    started = time.monotonic()
    process = await runtime.start(launch_data)
    assert [event async for event in runtime.events(process)] == []
    assert time.monotonic() - started < 15
    row = await container.dsh.supervisor.repository.get(process.run_id)
    assert row is not None and row.status == "completed"
    assert row.error is None
    assert not is_group_alive(process.pid)


async def test_approval_round_trip_then_result(container, monkeypatch, tmp_path):
    """审批请求不能被当成终态：父进程回传裁决后仍应正常流式并完成本轮。"""
    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path))
    monkeypatch.setattr(container.settings, "dsh_workspace", str(tmp_path))
    provider = sdk.SdkProvider("stub", "stub", "1")
    monkeypatch.setattr(sdk, "require_sdk", lambda _name: provider)
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json,sys\n"
        "json.loads(sys.stdin.readline())\n"
        "print(json.dumps({'type':'approval_request','data':{'id':'a1','kind':'tool',"
        "'tool':'fixture'}}),flush=True)\n"
        "response=json.loads(sys.stdin.readline())\n"
        "allow=bool(response['data']['allow'])\n"
        "text='allowed' if allow else 'denied'\n"
        "print(json.dumps({'type':'message','data':{'delta':text}}),flush=True)\n"
        "print(json.dumps({'type':'result','data':{'text':text,"
        "'session_id':'approval-session'}}),flush=True)\n",
        encoding="utf-8",
    )
    original = asyncio.create_subprocess_exec

    async def launch(_python, *_args, **kwargs):
        return await original(sys.executable, str(worker), **kwargs)

    monkeypatch.setattr(sdk.asyncio, "create_subprocess_exec", launch)
    runtime = sdk.SdkRuntime("codex", container)
    task = await container.task_repo.create(
        task_id=uuid.uuid4(), description="SDK fixture", priority=0, project_id=None, agent_id=None
    )
    task = SimpleNamespace(
        id=task.id, permission_mode="plan", model="test-model", workspace_root=str(tmp_path)
    )
    launch_data = await runtime.prepare(
        task=task,
        agent=SimpleNamespace(id_str="fixture"),
        run_id="sdk-approval",
        instruction="Test",
        channel=ModelChannel("openai", "https://example.test/v1", "canary"),
    )
    process = await runtime.start(launch_data)
    events = [event async for event in runtime.events(process)]
    assert [(event.type, event.data.get("text")) for event in events] == [("message", "denied")]
    row = await container.dsh.supervisor.repository.get(process.run_id)
    assert row is not None and row.status == "completed"
    assert row.error is None
    assert not is_group_alive(process.pid)


async def test_cancel_settles_run_and_reaps_worker(container, monkeypatch, tmp_path):
    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path))
    monkeypatch.setattr(container.settings, "dsh_workspace", str(tmp_path))
    monkeypatch.setattr(container.settings, "dsh_cancel_grace_seconds", 0.2)
    provider = sdk.SdkProvider("stub", "stub", "1")
    monkeypatch.setattr(sdk, "require_sdk", lambda _name: provider)
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json,sys,time\n"
        "json.loads(sys.stdin.readline())\n"
        # 尾随空格让流式投影不必暂缓整段（纯字母尾串会被当作未完成密钥前缀）
        "print(json.dumps({'type':'message','data':{'delta':'working '}}),flush=True)\n"
        "time.sleep(120)\n",
        encoding="utf-8",
    )
    original = asyncio.create_subprocess_exec

    async def launch(_python, *_args, **kwargs):
        return await original(sys.executable, str(worker), **kwargs)

    monkeypatch.setattr(sdk.asyncio, "create_subprocess_exec", launch)
    runtime = sdk.SdkRuntime("codex", container)
    task = await container.task_repo.create(
        task_id=uuid.uuid4(), description="SDK fixture", priority=0, project_id=None, agent_id=None
    )
    task = SimpleNamespace(
        id=task.id, permission_mode="plan", model="test-model", workspace_root=str(tmp_path)
    )
    launch_data = await runtime.prepare(
        task=task,
        agent=SimpleNamespace(id_str="fixture"),
        run_id="sdk-cancel",
        instruction="Test",
        channel=ModelChannel("openai", "https://example.test/v1", "canary"),
    )
    process = await runtime.start(launch_data)
    stream = runtime.events(process)
    first = await asyncio.wait_for(anext(stream), timeout=5)
    assert first.type == "message"
    await runtime.cancel(process)

    async def drain() -> list:
        return [event async for event in stream]

    assert await asyncio.wait_for(drain(), timeout=10) == []
    row = await container.dsh.supervisor.repository.get(process.run_id)
    assert row is not None and row.status == "cancelled"
    assert not is_group_alive(process.pid)


def test_worker_exits_after_terminal_packet_when_host_keeps_stdin_open(tmp_path):
    """回归：宿主不关 stdin 时，worker 发出终态包后必须自行退出（否则只能等 600s idle 超时）。"""
    state = tmp_path / "state"
    state.mkdir()
    request = {
        "type": "start",
        "data": {
            "run_id": "worker-exit",
            "task_id": "t1",
            "instruction": "hi",
            "cwd": str(tmp_path),
            "session_id": "",
            "state_dir": str(state),
            "model": "test-model",
            "permission_mode": "plan",
            "channel": {"provider": "openai", "base_url": "", "api_key": ""},
            "mcp": {},
        },
    }
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {
        key: os.environ[key]
        for key in ("PATH", "LANG", "PYTHONPATH", "SYSTEMROOT", "WINDIR")
        if key in os.environ
    }
    env.update(
        HOME=str(state),
        PYTHONPATH=os.pathsep.join(filter(None, (backend, env.get("PYTHONPATH")))),
        PYTHONUTF8="1",
    )
    process = subprocess.Popen(
        [sys.executable, "-m", "flux.core.agent_runtime.sdk_workers", "codex"],
        cwd=backend,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )
    try:
        assert process.stdin is not None
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        # 故意不关 stdin：模拟 sdk.py 在 worker 报错后仍持有写端
        assert process.stdout is not None
        return_code = process.wait(timeout=20)
        first = process.stdout.readline()
        assert process.stderr is not None
        stderr = process.stderr.read()
        assert first.strip(), f"worker exited {return_code} without a terminal packet: {stderr}"
        assert json.loads(first)["type"] == "error"
        assert return_code == 1
        assert "Fatal Python error" not in stderr
    finally:
        process.kill()
        process.communicate()
