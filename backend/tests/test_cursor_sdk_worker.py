from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from flux.core.agent_runtime.sdk_workers import cursor

AGENT_ID = "agent-aaaabbbb-cccc-1234-1234-aaaabbbbcccc"


class FakeSdk:
    def __init__(self) -> None:
        self.cancelled = False
        self.resumed = None
        self.options: dict[str, Any] = {}
        self.opened = False
        self.hold = False
        self.status = "finished"
        self.closed = 0

    async def launch_bridge(self, *, workspace):
        self.opened = True
        assert workspace.name == "cursor-plan"
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.closed += 1

    @property
    def agents(self):
        return self

    async def create(self, **options):
        self.options = options
        return self

    async def resume(self, session_id, options):
        self.resumed = session_id
        return await self.create(**options)

    @property
    def agent_id(self):
        return AGENT_ID

    async def send(self, instruction):
        assert instruction == "Plan the changes"
        return self

    async def iter_text(self):
        yield "first"
        if self.hold:
            await asyncio.Event().wait()
        yield " second"

    async def wait(self):
        return SimpleNamespace(status=self.status, result="first second")

    async def cancel(self):
        self.cancelled = True


@pytest.fixture
def sdk(monkeypatch):
    fake = FakeSdk()
    monkeypatch.setitem(
        sys.modules,
        "cursor_sdk",
        SimpleNamespace(AsyncClient=fake, LocalAgentOptions=SimpleNamespace),
    )
    monkeypatch.setenv("CURSOR_API_KEY", "fixture-cursor-token")
    return fake


@pytest.fixture
def request_data(tmp_path):
    repo = tmp_path / "project"
    hooks = repo / ".cursor"
    hooks.mkdir(parents=True)
    (hooks / "hooks.json").write_text('{"hooks":{}}', encoding="utf-8")
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    return {
        "instruction": "Plan the changes",
        "cwd": str(repo),
        "state_dir": str(state),
        "model": "explicit-model",
        "permission_mode": "plan",
        "channel": None,
    }


@pytest.mark.parametrize("previous", ["", AGENT_ID])
async def test_text_plan_and_resume_keep_tool_and_workspace_restrictions(
    sdk, request_data, previous
):
    events = []

    async def emit(kind, payload):
        events.append((kind, payload))

    result = await cursor.run({**request_data, "session_id": previous}, emit)
    assert result == {"session_id": AGENT_ID, "text": "first second"}
    assert events == [("message", {"delta": "first"}), ("message", {"delta": " second"})]
    assert sdk.resumed == (previous or None)
    assert sdk.options["model"] == "explicit-model"
    assert sdk.options["mode"] == "plan"
    assert sdk.options["tools"] == []
    assert sdk.options["disallowed_tools"] == ["mcp", "task"]
    assert sdk.options["mcp_servers"] == {}
    assert sdk.options["local"].setting_sources == []
    assert sdk.options["local"].cwd.parent.name == "state"
    assert sdk.closed == 2


@pytest.mark.parametrize(
    "override",
    [
        {"permission_mode": "unknown"},
        {"channel": {"provider": "openai", "api_key": "unused-fixture"}},
        {"session_id": "bc-project"},
        {"state_dir": ""},
    ],
)
async def test_rejects_incompatible_route_before_sdk(sdk, request_data, override):
    async def emit(*_):
        pytest.fail("unexpected event")

    with pytest.raises(ValueError, match="Cursor SDK"):
        await cursor.run({**request_data, **override}, emit)
    assert sdk.opened is False


async def test_cancels_pending_run_and_closes_bridge(sdk, request_data):
    sdk.hold = True
    streamed = asyncio.Event()

    async def emit(*_):
        streamed.set()

    task = asyncio.create_task(cursor.run(request_data, emit))
    await asyncio.wait_for(streamed.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sdk.cancelled
    assert sdk.closed == 2


async def test_failed_terminal_state_does_not_become_success(sdk, request_data):
    sdk.status = "error"

    async def emit(*_):
        pass

    with pytest.raises(RuntimeError, match="Cursor SDK 执行失败"):
        await cursor.run(request_data, emit)
