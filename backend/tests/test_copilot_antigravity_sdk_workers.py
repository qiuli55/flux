from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from flux.core.agent_runtime.sdk_workers import antigravity, copilot
from flux.errors import ConfigurationError

_SECRET = "fixture-api-key"
_PROMPT = "准备两步计划\n读取说明"


def _request(tmp_path: Path, provider: str) -> dict:
    return {
        "instruction": _PROMPT,
        "cwd": str(tmp_path),
        "model": "fixture-model",
        "session_id": "old-acp-id",
        "permission_mode": "plan",
        "channel": {
            "provider": provider,
            "base_url": "https://example.test/api",
            "api_key": _SECRET,
        },
    }


class _Value(SimpleNamespace):
    def __init__(self, value="", **kwargs):
        super().__init__(content=value, delta_content=value, text=value, **kwargs)


class _Message(_Value):
    pass


class _Delta(_Value):
    pass


class _Thought(_Value):
    pass


class _ToolStart(_Value):
    pass


class _ToolEnd(_Value):
    pass


class _Failure(_Value):
    pass


class _AsyncResource:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def _install_copilot(monkeypatch, seen, *, fail=False, idle=None):
    class Session(_AsyncResource):
        def on(self, receive):
            self.receive = receive

            def unsubscribe():
                seen["unsubscribed"] = True

            return unsubscribe

        async def send_and_wait(self, prompt, **kwargs):
            seen["prompt"] = prompt
            seen["turn"] = kwargs
            for data in seen.get("tools", []):
                self.receive(SimpleNamespace(agent_id=None, data=data))
            for data in (_Thought("先想"), _Delta("拟定"), _Delta("计划")):
                self.receive(SimpleNamespace(agent_id=None, data=data))
            self.receive(SimpleNamespace(agent_id="subagent", data=_Delta("不应混入主回答")))
            if idle:
                idle.set()
                await asyncio.Future()
            if fail:
                self.receive(SimpleNamespace(agent_id=None, data=_Failure(_SECRET)))
            return SimpleNamespace(data=_Message("拟定计划"))

        async def abort(self):
            seen["aborted"] = True

    class Client(_AsyncResource):
        def __init__(self, **kwargs):
            seen["client"] = kwargs

        async def create_session(self, **kwargs):
            seen["session"] = kwargs
            return Session()

    def inprocess(**kwargs):
        seen["runtime"] = kwargs
        return "ffi"

    monkeypatch.setitem(
        sys.modules,
        "copilot",
        SimpleNamespace(
            CopilotClient=Client,
            RuntimeConnection=SimpleNamespace(for_inprocess=inprocess),
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "copilot.rpc",
        SimpleNamespace(PermissionDecisionReject=SimpleNamespace),
    )
    monkeypatch.setitem(
        sys.modules,
        "copilot.session_events",
        SimpleNamespace(
            AssistantMessageData=_Message,
            AssistantMessageDeltaData=_Delta,
            AssistantReasoningDeltaData=_Thought,
            SessionErrorData=_Failure,
            ToolExecutionStartData=_ToolStart,
            ToolExecutionCompleteData=_ToolEnd,
        ),
    )


async def test_copilot_uses_in_process_sdk_and_routes_only_to_selected_key(monkeypatch, tmp_path):
    seen = {}
    events = []
    _install_copilot(monkeypatch, seen)
    monkeypatch.setenv("FLUX_COPILOT_GITHUB_TOKEN", "fixture-account-token")

    async def emit(kind, data):
        events.append((kind, data["delta"]))

    result = await copilot.run(_request(tmp_path, "openai_compatible"), emit)

    assert seen["client"]["runtime"] == "ffi"
    assert seen["client"]["github"] == {"use_logged_in_user": False}
    assert seen["session"]["github"] == {"capi": {"enabled": False}}
    assert seen["session"]["inference"]["providers"][0]["api_key"] == _SECRET
    assert seen["session"]["tools"] == {"available_tools": []}
    assert seen["session"]["permissions"]["mode"] == "manual"
    assert seen["session"]["permissions"]["on_request"](object(), object()).feedback
    assert seen["session"]["enable_config_discovery"] is False
    assert seen["session"]["working_directory"] == seen["runtime"]["base_directory"]
    assert seen["session"]["working_directory"] != str(tmp_path)
    assert seen["session"]["hooks"] == {
        "enable_repository_hooks": False,
        "enable_host_hooks": False,
    }
    assert seen["session"]["mcp"] == {"servers": {}}
    assert seen["prompt"] == _PROMPT
    assert seen["turn"]["agent_mode"] == "plan"
    assert seen["unsubscribed"]
    assert not Path(seen["runtime"]["base_directory"]).exists()
    assert events == [("thinking", "先想"), ("message", "拟定"), ("message", "计划")]
    assert result == {"session_id": "", "text": "拟定计划"}


async def test_copilot_explicit_github_account_lane_does_not_set_byok(monkeypatch, tmp_path):
    seen = {}
    _install_copilot(monkeypatch, seen)
    monkeypatch.setenv("FLUX_COPILOT_GITHUB_TOKEN", "fixture-node-token")
    req = _request(tmp_path, "openai")
    req.update(channel=None, model="")

    async def emit(kind, data):
        pass

    await copilot.run(req, emit)
    assert seen["session"]["model"] == "auto"
    assert seen["session"]["github"]["token"] == "fixture-node-token"
    assert seen["session"]["inference"] == {}


async def test_copilot_redacts_provider_failures(monkeypatch, tmp_path):
    _install_copilot(monkeypatch, {}, fail=True)

    async def emit(kind, data):
        pass

    with pytest.raises(ConfigurationError) as error:
        await copilot.run(_request(tmp_path, "openai"), emit)

    assert _SECRET not in str(error.value)


async def test_copilot_cancels_vendor_turn_and_removes_handler(monkeypatch, tmp_path):
    seen = {}
    idle = asyncio.Event()
    _install_copilot(monkeypatch, seen, idle=idle)

    async def emit(kind, data):
        pass

    task = asyncio.create_task(copilot.run(_request(tmp_path, "openai"), emit))
    await asyncio.wait_for(idle.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert seen["aborted"] and seen["unsubscribed"]


def _install_google(monkeypatch, seen, *, stop_reason="UNSPECIFIED"):
    class Response:
        @property
        async def chunks(self):
            for chunk in seen.get("tools", []):
                yield chunk
            yield _Thought("考虑")
            yield _Delta("只读计划")

        async def text(self):
            return "只读计划"

    class Agent(_AsyncResource):
        def __init__(self, config):
            seen["config"] = config

        async def chat(self, prompt):
            seen["prompt"] = prompt
            response = Response()
            response.stop_reason = stop_reason
            return response

    monkeypatch.setitem(
        sys.modules,
        "google.antigravity",
        SimpleNamespace(
            Agent=Agent,
            GeminiAPIEndpoint=SimpleNamespace,
            LocalAgentConfig=SimpleNamespace,
            ModelTarget=SimpleNamespace,
            types=SimpleNamespace(
                CapabilitiesConfig=SimpleNamespace,
                McpStreamableHttpServer=SimpleNamespace,
                BuiltinTools=SimpleNamespace(read_only=lambda: ["read_file"]),
                Text=_Delta,
                Thought=_Thought,
                ToolCall=_ToolStart,
                ToolResult=_ToolEnd,
                StopReason=SimpleNamespace(UNSPECIFIED="UNSPECIFIED"),
            ),
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "google.antigravity.hooks",
        SimpleNamespace(
            policy=SimpleNamespace(
                deny=lambda pattern: ("deny", pattern),
                allow=lambda x: [("allow", x.name)] if hasattr(x, "name") else ("allow", x),
            )
        ),
    )


async def test_antigravity_streams_through_selected_gemini_key_in_isolated_profile(
    monkeypatch, tmp_path
):
    seen = {}
    events = []
    _install_google(monkeypatch, seen)

    async def emit(kind, data):
        events.append((kind, data["delta"]))

    result = await antigravity.run(_request(tmp_path, "gemini"), emit)
    config = seen["config"]
    assert seen["prompt"] == _PROMPT
    assert config.model.name == "fixture-model"
    assert config.model.endpoint.base_url == "https://example.test/api"
    assert config.model.endpoint.api_key == _SECRET
    assert not config.vertex
    assert config.capabilities.enabled_tools == []
    assert not config.capabilities.enable_subagents
    assert config.policies == [("deny", "*")]
    assert config.mcp_servers == [] and config.subagents == []
    assert config.workspaces[0] != str(tmp_path)
    assert not Path(config.save_dir).parent.exists()
    assert events == [("thinking", "考虑"), ("message", "只读计划")]
    assert result == {"session_id": "", "text": "只读计划"}


async def test_antigravity_quota_stop_is_failure_after_streamed_text(monkeypatch, tmp_path):
    _install_google(monkeypatch, {}, stop_reason="QUOTA_EXHAUSTED")

    async def emit(kind, data):
        pass

    with pytest.raises(ConfigurationError, match="额度"):
        await antigravity.run(_request(tmp_path, "gemini"), emit)


@pytest.mark.parametrize(
    ("worker", "provider"), [(copilot, "openai_compatible"), (antigravity, "gemini")]
)
async def test_sdk_worker_rejects_bad_channel_before_calling_sdk(
    monkeypatch, tmp_path, worker, provider
):
    """密钥通道协议不匹配时，必须在调用 SDK 之前就拒绝（不产生任何事件）。

    历史断言曾要求 `full` 模式也被拒绝——那是「SDK 只开放只读计划」时期的契约；
    2080037a 起 Copilot / Antigravity 已开放全权限模式（`test_sdk_rollout` 的
    `FULL_CAPABILITY_SDK_RUNTIMES` 同源），所以这里只保留通道校验这一条。
    """
    seen = {}
    if worker is copilot:
        _install_copilot(monkeypatch, seen)
    else:
        _install_google(monkeypatch, seen)

    async def emit(kind, data):
        pytest.fail("must reject before calling SDK")

    req = _request(tmp_path, provider)
    req["channel"]["provider"] = "other"
    with pytest.raises(ConfigurationError, match="密钥通道"):
        await worker.run(req, emit)
    assert not seen


@pytest.mark.asyncio
async def test_antigravity_normal_scopes_tools_to_reads_and_flux(monkeypatch, tmp_path):
    seen = {}
    _install_google(monkeypatch, seen)

    async def emit(*args):
        pass

    req = dict(
        _request(tmp_path, "gemini"), permission_mode="normal", mcp_url="http://127.0.0.1:9999/mcp"
    )
    await antigravity.run(req, emit)
    assert seen["config"].policies == [("deny", "*"), ("allow", "read_file"), ("allow", "flux")]


async def test_copilot_normal_explicit_flux_tools(monkeypatch, tmp_path):
    seen = {}
    _install_copilot(monkeypatch, seen)

    async def emit(*args):
        pass

    req = dict(
        _request(tmp_path, "openai"), permission_mode="normal", mcp_url="http://127.0.0.1:9999/mcp"
    )
    await copilot.run(req, emit)
    assert seen["session"]["tools"] == {"available_tools": ["mcp:*"]}
    assert list(seen["session"]["mcp"]["servers"]) == ["flux"]


@pytest.mark.parametrize("provider", ["gemini", "openai_compatible"])
async def test_stream_tool_pairs(monkeypatch, tmp_path, provider):
    args = {"path": "main.py", "token": _SECRET}
    if provider == "gemini":
        seen = {
            "tools": [
                _ToolStart(name="read_file", id="x", args=args),
                _ToolEnd(name="read_file", id="x", error="failed", exception=None),
            ]
        }
        _install_google(monkeypatch, seen)
        worker = antigravity
    else:
        seen = {
            "tools": [
                _ToolStart(tool_call_id="x", tool_name="read_file", arguments=args),
                _ToolEnd(tool_call_id="x", success=False),
            ]
        }
        _install_copilot(monkeypatch, seen)
        worker = copilot
    events = []

    async def emit(kind, data):
        events.append((kind, data))

    await worker.run(_request(tmp_path, provider), emit)
    assert [kind for kind, _ in events[:2]] == ["tool_call", "tool_result"]
    assert events[0][1]["detail"] == "main.py"
    assert events[0][1]["call_id"] == events[1][1]["call_id"] == "x"
    assert events[1][1]["status"] == "failed"
    assert _SECRET not in repr(events)
