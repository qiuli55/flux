"""Regression tests for scoped Claude SDK planning turns."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from flux.core.agent_runtime.sdk_workers.claude_code import run
from flux.errors import ConfigurationError


def _request(directory: Path, **changes: Any) -> dict[str, Any]:
    return {
        "permission_mode": "plan",
        "instruction": "Plan a documentation update",
        "cwd": str(directory),
        "state_dir": str(directory),
        "model": "test-claude",
        "channel": {
            "provider": "anthropic",
            "api_key": "test-claude-key",
            "base_url": "https://example.invalid",
        },
        **changes,
    }


async def _ignore(_kind: str, _event: dict[str, Any]) -> None:
    pass


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"permission_mode": "invalid_mode"}, "不支持的权限模式"),
        ({"channel": {"provider": "claude_subscription"}}, "Anthropic 密钥或配置了 AC 格式端点"),
        ({"channel": {"provider": "anthropic", "api_key": ""}}, "所选 Anthropic 密钥不可用"),
        ({"model": ""}, "指定模型"),
        ({"state_dir": "."}, "隔离会话目录"),
    ],
)
async def test_invalid_request_is_rejected_before_start(
    tmp_path: Path, changes: dict[str, Any], error: str
) -> None:
    with pytest.raises(ConfigurationError, match=error):
        await run(_request(tmp_path, **changes), _ignore)
    assert not (tmp_path / "claude").exists()


@pytest.fixture
def stubbed_sdk(monkeypatch: pytest.MonkeyPatch):
    sdk = pytest.importorskip("claude_agent_sdk")
    from claude_agent_sdk.types import StreamEvent

    session = str(uuid4())

    class StubClient:
        calls: list[Any] = []
        result_error = False
        started = asyncio.Event()
        stall = False
        interrupted = False
        closed = False

        def __init__(self, *, options):
            self.options = options
            self.calls.append(options)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            type(self).closed = True

        async def query(self, prompt):
            contents = [item["message"]["content"] async for item in prompt]
            assert contents == ["Plan a documentation update"]

        async def interrupt(self):
            type(self).interrupted = True

        async def receive_response(self):
            self.started.set()
            if self.stall:
                await asyncio.Event().wait()
            yield StreamEvent(
                uuid="event",
                session_id=session,
                event={
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": "Check the README."},
                },
            )
            yield sdk.AssistantMessage(
                content=[sdk.TextBlock(text="Check the README.")], model="test-claude"
            )
            yield sdk.ResultMessage(
                subtype="success",
                duration_ms=1,
                duration_api_ms=1,
                is_error=self.result_error,
                num_turns=1,
                session_id=session,
            )

    monkeypatch.setattr(sdk, "ClaudeSDKClient", StubClient)
    return StubClient, session


async def test_streamed_text_and_session_are_scoped_to_the_selected_route(
    tmp_path: Path, stubbed_sdk
) -> None:
    stub, session = stubbed_sdk
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, event: dict[str, Any]) -> None:
        events.append((kind, event))

    result = await run(_request(tmp_path, session_id=str(uuid4())), emit)
    assert result == {"session_id": session, "text": "Check the README."}
    assert events == [("message", {"delta": "Check the README."})]
    options = stub.calls[0]
    assert options.resume is None
    assert options.tools == []
    assert options.setting_sources == []
    assert options.strict_mcp_config
    assert options.verbatim_prompts
    assert options.mcp_servers == {}
    assert options.permission_mode == "plan"
    assert options.env["ANTHROPIC_API_KEY"] == "test-claude-key"
    assert not options.env["CLAUDE_CODE_OAUTH_TOKEN"]
    decision = await options.can_use_tool("Bash", {"command": "echo blocked"}, None)
    assert decision.behavior == "deny"
    assert (tmp_path / "claude" / "flux-sdk-session").read_text() == session
    await run(_request(tmp_path, session_id=session), _ignore)
    assert stub.calls[-1].resume == session
    separate = tmp_path / "other-account"
    separate.mkdir()
    await run(_request(separate, session_id=session), _ignore)
    assert stub.calls[-1].resume is None


async def test_sdk_failure_never_records_a_successful_session(tmp_path: Path, stubbed_sdk) -> None:
    stub, _ = stubbed_sdk
    stub.result_error = True
    with pytest.raises(ConfigurationError, match="未返回成功终态"):
        await run(_request(tmp_path), _ignore)
    assert not (tmp_path / "claude" / "flux-sdk-session").exists()


async def test_cancellation_interrupts_and_closes_sdk_client(tmp_path: Path, stubbed_sdk) -> None:
    stub, _ = stubbed_sdk
    stub.stall = True
    task = asyncio.create_task(run(_request(tmp_path), _ignore))
    await asyncio.wait_for(stub.started.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stub.interrupted and stub.closed
    assert not (tmp_path / "claude" / "flux-sdk-session").exists()
