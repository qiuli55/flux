"""SDK worker 命令 stdout 增量 → 任务流的端到端回归。

用真实子进程（stub worker）跑通 `SdkRuntime._consume`：worker 依次吐
`tool_call / tool_output / tool_output / tool_result`，断言任务流里同 call_id 的
output 事件按序追加、seq 单调，且增量不进 Run 事件队列（否则长命令会冲爆队列）。
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from types import SimpleNamespace

from flux.core.agent_runtime.runtimes import sdk
from flux.core.agent_runtime.runtimes.base import ModelChannel


async def test_sdk_tool_output_streams_into_task_stream(container, monkeypatch, tmp_path):
    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path))
    monkeypatch.setattr(container.settings, "dsh_workspace", str(tmp_path))
    provider = sdk.SdkProvider("stub", "stub", "1")
    monkeypatch.setattr(sdk, "require_sdk", lambda _name: provider)
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import json,sys\n"
        "json.loads(sys.stdin.readline())\n"
        "print(json.dumps({'type':'tool_call','data':{'call_id':'c1','name':'shell',"
        "'input':'npm test'}}),flush=True)\n"
        "for chunk in ['PASS a\\n', 'PASS b\\n']:\n"
        " print(json.dumps({'type':'tool_output','data':{'call_id':'c1','output':chunk}}),"
        "flush=True)\n"
        "print(json.dumps({'type':'tool_result','data':{'call_id':'c1','name':'shell',"
        "'output':'PASS a\\nPASS b\\n','is_error':False}}),flush=True)\n"
        "print(json.dumps({'type':'result','data':{'text':'done',"
        "'session_id':'output-session'}}),flush=True)\n",
        encoding="utf-8",
    )
    original = asyncio.create_subprocess_exec

    async def launch(_python, *_args, **kwargs):
        return await original(sys.executable, str(worker), **kwargs)

    monkeypatch.setattr(sdk.asyncio, "create_subprocess_exec", launch)
    runtime = sdk.SdkRuntime("codex", container)
    task = await container.task_repo.create(
        task_id=uuid.uuid4(), description="SDK output", priority=0, project_id=None, agent_id=None
    )
    task = SimpleNamespace(
        id=task.id, permission_mode="plan", model="test-model", workspace_root=str(tmp_path)
    )
    launch_data = await runtime.prepare(
        task=task,
        agent=SimpleNamespace(id_str="fixture"),
        run_id="sdk-output",
        instruction="Test",
        channel=ModelChannel("openai", "https://example.test/v1", "canary"),
    )
    container.task_stream.bind_run(launch_data.run_id, str(task.id))
    process = await runtime.start(launch_data)
    events = [event async for event in runtime.events(process)]

    # 增量包不进 Run 事件队列：只有 tool_call / tool_result 两个统一事件
    assert [event.type for event in events] == ["tool_call", "tool_result"]

    streamed = [
        event
        for event in container.task_stream.poll(task.id)
        if event.data.get("event_type") == "tool_output"
    ]
    assert [event.data["call_id"] for event in streamed] == ["c1", "c1"]
    assert "".join(event.data["output"] for event in streamed) == "PASS a\nPASS b"
    assert [event.seq for event in streamed] == sorted(event.seq for event in streamed)

    row = await container.dsh.supervisor.repository.get(process.run_id)
    assert row is not None and row.status == "completed"
