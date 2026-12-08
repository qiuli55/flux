from __future__ import annotations

import asyncio
import sys
import uuid
from types import SimpleNamespace

import pytest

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
