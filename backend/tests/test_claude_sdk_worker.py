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
        (
            {"channel": {"provider": "claude_subscription"}},
            "所选 Claude 订阅需要重新登录",
        ),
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
        result_text: str | None = None
        api_error_status: int | None = None
        failure: BaseException | None = None
        system_messages: list[Any] = []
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
            if self.failure is not None:
                raise self.failure
            for message in self.system_messages:
                yield message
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
                result=self.result_text,
                api_error_status=self.api_error_status,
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
    # 0.2.190 的 ClaudeAgentOptions.tools 默认是 None（不额外收窄内置工具集）
    assert options.tools is None
    assert options.setting_sources == []
    assert options.strict_mcp_config
    assert options.verbatim_prompts
    assert options.mcp_servers == {}
    assert options.permission_mode == "plan"
    assert options.env["ANTHROPIC_API_KEY"] == "test-claude-key"
    assert options.env["ANTHROPIC_AUTH_TOKEN"] == ""
    assert options.env["CLAUDE_CODE_OAUTH_TOKEN"] == ""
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
    with pytest.raises(ConfigurationError, match="未给出原因"):
        await run(_request(tmp_path), _ignore)
    assert not (tmp_path / "claude" / "flux-sdk-session").exists()


async def test_api_failure_keeps_the_real_upstream_reason(tmp_path: Path, stubbed_sdk) -> None:
    """`is_error` + subtype=success 的 API 失败必须带出 result 正文，而不是通用文案。"""
    stub, _ = stubbed_sdk
    stub.result_error = True
    stub.result_text = "API Error: 401 invalid x-api-key"
    with pytest.raises(ConfigurationError, match="401 invalid x-api-key") as failure:
        await run(_request(tmp_path), _ignore)
    assert "执行失败，请检查节点依赖" not in str(failure.value)
    assert not (tmp_path / "claude" / "flux-sdk-session").exists()


async def test_http_status_is_reported_when_upstream_gives_no_prose(
    tmp_path: Path, stubbed_sdk
) -> None:
    stub, _ = stubbed_sdk
    stub.result_error = True
    stub.api_error_status = 529
    with pytest.raises(ConfigurationError, match="HTTP 529"):
        await run(_request(tmp_path), _ignore)


async def test_sdk_terminal_exception_text_is_forwarded(tmp_path: Path, stubbed_sdk) -> None:
    """SDK 抛出的 ResultError/ProcessError 文案（CLI 报的根因）不能被通用句吞掉。"""
    stub, _ = stubbed_sdk
    from claude_agent_sdk import ResultError

    stub.failure = ResultError("Claude Code returned an error result: No API key available")
    with pytest.raises(ConfigurationError, match="No API key available") as failure:
        await run(_request(tmp_path), _ignore)
    assert "执行失败，请检查节点依赖" not in str(failure.value)


async def test_aios_errors_are_not_rewritten(tmp_path: Path, stubbed_sdk) -> None:
    from flux.errors import ProviderAuthError

    stub, _ = stubbed_sdk
    stub.failure = ProviderAuthError("所选 Anthropic 密钥无效")
    with pytest.raises(ProviderAuthError, match="所选 Anthropic 密钥无效"):
        await run(_request(tmp_path), _ignore)


async def test_auth_retry_loop_is_aborted_on_first_attempt(tmp_path: Path, stubbed_sdk) -> None:
    """CLI 对 401 会重试约 10 次（数分钟）；第一次 api_retry 就必须给出可读原因。"""
    stub, _ = stubbed_sdk
    sdk = pytest.importorskip("claude_agent_sdk")
    stub.system_messages = [
        sdk.SystemMessage(
            subtype="api_retry",
            data={
                "attempt": 1,
                "max_retries": 10,
                "error_status": 401,
                "error": "authentication_failed",
            },
        )
    ]
    with pytest.raises(ConfigurationError, match="HTTP 401 authentication_failed") as failure:
        await run(_request(tmp_path), _ignore)
    assert "1/10" in str(failure.value)
    assert not (tmp_path / "claude" / "flux-sdk-session").exists()


async def test_transient_retry_keeps_waiting(tmp_path: Path, stubbed_sdk) -> None:
    """5xx/限流属于可恢复重试，不能被当成终态失败；期间要刷新宿主空闲计时。"""
    stub, session = stubbed_sdk
    sdk = pytest.importorskip("claude_agent_sdk")
    stub.system_messages = [
        sdk.SystemMessage(
            subtype="api_retry",
            data={"attempt": 1, "max_retries": 10, "error_status": 529, "error": "overloaded"},
        )
    ]
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, event: dict[str, Any]) -> None:
        events.append((kind, event))

    result = await run(_request(tmp_path), emit)
    assert result == {"session_id": session, "text": "Check the README."}
    assert events[0][0] == "progress"
    assert events[1:] == [("message", {"delta": "Check the README."})]


async def test_subscription_channel_uses_oauth_token_without_api_key(
    tmp_path: Path, stubbed_sdk
) -> None:
    stub, _ = stubbed_sdk
    await run(
        _request(
            tmp_path,
            channel={"provider": "claude_subscription", "api_key": "sk-ant-oat01-subscription"},
        ),
        _ignore,
    )
    env = stub.calls[-1].env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-subscription"
    assert env["ANTHROPIC_API_KEY"] == ""
    assert env["ANTHROPIC_BASE_URL"] == ""


async def test_native_account_channel_reads_token_from_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stubbed_sdk
) -> None:
    stub, _ = stubbed_sdk
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-ant-oat01-flux-account")
    await run(_request(tmp_path, channel=None), _ignore)
    env = stub.calls[-1].env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat01-flux-account"
    assert env["ANTHROPIC_API_KEY"] == ""


async def test_native_account_channel_without_login_fails_fast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    with pytest.raises(ConfigurationError, match="Claude 订阅登录"):
        await run(_request(tmp_path, channel=None), _ignore)
    assert not (tmp_path / "claude").exists()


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


async def test_claude_tool_end_matches_start(tmp_path, stubbed_sdk):
    import claude_agent_sdk as sdk

    stub, _ = stubbed_sdk
    stub.system_messages = [
        sdk.AssistantMessage(
            content=[sdk.ToolUseBlock(id="x", name="Read", input={"path": "app.py"})], model="test"
        ),
        sdk.UserMessage(content=[sdk.ToolResultBlock(tool_use_id="x", is_error=True)]),
    ]
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    await run(_request(tmp_path), emit)
    assert events[0][1]["detail"] == "app.py"
    assert events[1][0] == "tool_result"
    assert events[1][1]["call_id"] == "x" and events[1][1]["status"] == "failed"
