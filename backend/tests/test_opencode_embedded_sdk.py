"""Optional smoke against the pinned SDK with a synthetic local upstream."""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from flux.core.agent_runtime.runtimes.base import ModelChannel
from flux.core.agent_runtime.runtimes.sdk import SdkRuntime, require_sdk
from flux.errors import ConflictError


async def test_opencode_sdk_streams_and_resumes_vault_turn(container, monkeypatch, tmp_path):
    try:
        require_sdk("opencode")
    except ConflictError:
        pytest.skip("OpenCode SDK test requires the optional locked Node dependencies")

    requests = []

    class ModelEndpoint(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):  # noqa: N802
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), payload))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta, finish in [
                ({"role": "assistant", "content": "checked"}, None),
                ({}, "stop"),
            ]:
                chunk = {
                    "id": "fixture",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": "sdk-fixture",
                    "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    monkeypatch.setattr(container.settings, "dsh_home", str(tmp_path / "dsh"))
    runtime = SdkRuntime("opencode", container)
    task = await container.task_repo.create(
        task_id=uuid.uuid4(), description="SDK stream", priority=0, project_id=None, agent_id=None
    )
    task = SimpleNamespace(
        id=task.id, permission_mode="plan", model="sdk-fixture", workspace_root=str(tmp_path)
    )
    agent = SimpleNamespace(id_str="fixture")
    with ThreadingHTTPServer(("127.0.0.1", 0), ModelEndpoint) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            channel = ModelChannel(
                "openai_compatible", f"http://127.0.0.1:{server.server_port}/v1", "fake-vault-key"
            )
            for turn, mode in enumerate(("plan", "plan", "normal", "plan"), start=1):
                task.permission_mode = mode
                launch = await runtime.prepare(
                    task=task,
                    agent=agent,
                    run_id=f"embedded-opencode-{turn}",
                    instruction=f"Synthetic user turn {turn}",
                    channel=channel,
                )
                process = await runtime.start(launch)

                async def collect(proc):
                    messages = [
                        event.data["text"]
                        async for event in runtime.events(proc)
                        if event.type == "message"
                    ]
                    return "".join(messages)

                assert await asyncio.wait_for(collect(process), timeout=25) == "checked"
                run = await container.dsh.supervisor.repository.get(process.run_id)
                assert run is not None and run.status == "completed"
            assert len(requests) == 4
            for index, (path, auth, payload) in enumerate(requests):
                assert path == "/v1/chat/completions" and auth == "Bearer fake-vault-key"
                assert payload["model"] == "sdk-fixture"
                assert bool(payload.get("tools")) == (index == 2)
            normal_messages = json.dumps(requests[2][2]["messages"])
            assert "Synthetic user turn 1" not in normal_messages
            plan_messages = json.dumps(requests[3][2]["messages"])
            for turn in (1, 2, 4):
                assert f"Synthetic user turn {turn}" in plan_messages
            assert "Synthetic user turn 3" not in plan_messages
        finally:
            await asyncio.to_thread(server.shutdown)
            thread.join(timeout=2)
