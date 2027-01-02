"""Phase 0-3 官方 SDK 渐进迁移底座与双端点/审批/会话隔离测试。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from flux.config import Settings
from flux.core.agent_runtime.runtimes.base import ModelChannel, RuntimeLaunch
from flux.core.agent_runtime.runtimes.routing import (
    build_execution_snapshot,
    execution_backend_for,
    parse_sdk_enabled_runtimes,
    sdk_enabled_for,
)
from flux.core.agent_runtime.runtimes.runtime_support import evaluate_sdk_approval
from flux.core.agent_runtime.runtimes.sdk import SDK_PROVIDERS, _state_directory
from flux.core.agent_runtime.sdk_workers.claude_code import _build_mcp_servers, _settings
from flux.core.agent_runtime.sdk_workers.codex import _child_env
from flux.core.agent_runtime.sdk_workers.copilot import _model_settings as copilot_model_settings
from flux.core.permissions.capabilities import supported_permission_modes


def test_fine_grained_sdk_routing_replaces_coarse_toggle() -> None:
    s_default = Settings()
    assert not sdk_enabled_for(s_default, "opencode")
    assert execution_backend_for(s_default, "dsh") == "dsh"
    assert execution_backend_for(s_default, "opencode") == "legacy_cli"

    s_partial = Settings(sdk_enabled_runtimes="opencode,codex")
    assert parse_sdk_enabled_runtimes(s_partial) == frozenset({"opencode", "codex"})
    assert sdk_enabled_for(s_partial, "opencode")
    assert sdk_enabled_for(s_partial, "codex")
    assert not sdk_enabled_for(s_partial, "claude-code")
    assert execution_backend_for(s_partial, "opencode") == "sdk"
    assert execution_backend_for(s_partial, "claude-code") == "legacy_cli"

    s_all = Settings(agent_sdk_only=True)
    assert sdk_enabled_for(s_all, "claude-code")
    assert not sdk_enabled_for(s_all, "dsh")


def test_full_capability_sdk_runtimes_expose_all_permission_modes() -> None:
    for rt in ("opencode", "codex", "claude-code", "antigravity", "cursor", "copilot"):
        modes = supported_permission_modes(rt, sdk_only=True)
        assert {"plan", "normal", "full", "unattended"} <= modes
    assert supported_permission_modes("kiro", sdk_only=True) == frozenset()


def test_state_directory_survives_api_key_rotation_but_isolates_account_switch(
    tmp_path: Path,
) -> None:
    def make_launch(api_key: str, key_id: str, account_identity: str = "") -> RuntimeLaunch:
        return RuntimeLaunch(
            runtime_id="codex",
            run_id="run-1",
            instruction="hi",
            cwd=str(tmp_path),
            model="gpt-5",
            agent_id="agent-1",
            task_id="task-1",
            channel=ModelChannel(
                provider="openai_compatible",
                base_url="https://api.example.com/v1",
                api_key=api_key,
                key_id=key_id,
                account_identity=account_identity,
            ),
        )

    provider = SDK_PROVIDERS["codex"]
    dir_old_key = _state_directory(tmp_path, make_launch("sk-old-1111", "key-A"), provider)
    dir_rotated_key = _state_directory(tmp_path, make_launch("sk-new-9999", "key-A"), provider)
    dir_other_account = _state_directory(tmp_path, make_launch("sk-new-9999", "key-B"), provider)

    assert dir_old_key == dir_rotated_key
    assert dir_old_key != dir_other_account


def test_execution_snapshot_omits_secrets_and_detects_ac_endpoint() -> None:
    channel = ModelChannel(
        provider="openai_compatible",
        base_url="https://openai.example.com/v1",
        anthropic_base_url="https://ac.example.com",
        api_key="sk-super-secret-value",
        key_id="key-123",
        label="双协议中转",
    )
    snap = build_execution_snapshot(
        execution_backend="sdk",
        runtime_id="claude-code",
        agent_id="agent-1",
        model="claude-sonnet-4-5",
        permission_mode="normal",
        thinking_level="high",
        channel=channel,
    )
    assert snap["execution_backend"] == "sdk"
    assert snap["endpoint_kind"] == "ac"
    assert snap["endpoint"] == "https://ac.example.com"
    assert snap["protocol"] == "messages"
    assert "sk-super-secret-value" not in str(snap)


@pytest.mark.asyncio
async def test_evaluate_sdk_approval_blocks_plan_and_protected_paths() -> None:
    dummy = SimpleNamespace()
    allow, reason = await evaluate_sdk_approval(
        dummy,
        runtime_id="codex",
        run_id="r1",
        mode="plan",
        payload={"kind": "command", "command": "ls"},
    )
    assert allow is False
    assert "只读" in reason

    allow_env, reason_env = await evaluate_sdk_approval(
        dummy,
        runtime_id="codex",
        run_id="r1",
        mode="full",
        payload={"kind": "edit", "path": ".env"},
    )
    assert allow_env is False
    assert "受保护" in reason_env

    allow_code, _ = await evaluate_sdk_approval(
        dummy,
        runtime_id="codex",
        run_id="r1",
        mode="full",
        payload={"kind": "edit", "path": "src/app.py"},
    )
    assert allow_code is True


def test_codex_claude_and_copilot_workers_accept_full_modes_mcp_and_ac(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    work_dir = tmp_path / "work"
    state_dir.mkdir()
    work_dir.mkdir()

    # Codex normal mode + MCP injection + thinking. codex 0.174 已不接受 chat 协议，
    # 历史密钥里残留的 wire_api="chat" 必须在发 Run 前明确拒绝，而不是静默改写成 responses
    # （只实现 chat/completions 的网关会被这个改写骗过，错误拖到运行期才暴露）。
    with pytest.raises(ValueError, match="Responses API"):
        _child_env(
            {
                "state_dir": str(state_dir),
                "cwd": str(work_dir),
                "model": "deepseek-v4-pro",
                "thinking_level": "high",
                "channel": {
                    "provider": "openai_compatible",
                    "base_url": "https://api.example.com/v1",
                    "api_key": "sk-codex-test",
                    "wire_api": "chat",
                },
            },
            mode="normal",
        )
    assert not (state_dir / "codex-home" / "config.toml").exists()

    ws, env, prov = _child_env(
        {
            "state_dir": str(state_dir),
            "cwd": str(work_dir),
            "model": "deepseek-v4-pro",
            "thinking_level": "high",
            "channel": {
                "provider": "openai_compatible",
                "base_url": "https://api.example.com/v1",
                "api_key": "sk-codex-test",
                "wire_api": "responses",
            },
            "mcp": {
                "flux": {
                    "url": "http://127.0.0.1:8801/mcp",
                    "headers": {"Authorization": "Bearer fxt_abc", "X-Flux-Run-Id": "run-1"},
                }
            },
        },
        mode="normal",
    )
    assert ws == work_dir
    assert prov == "flux_sdk_provider"
    assert env["FLUX_CODEX_SDK_API_KEY"] == "sk-codex-test"
    toml_text = (state_dir / "codex-home" / "config.toml").read_text(encoding="utf-8")
    assert 'wire_api = "responses"' in toml_text
    assert 'wire_api = "chat"' not in toml_text
    assert 'model_reasoning_effort = "high"' in toml_text
    assert "[mcp_servers.flux]" in toml_text
    assert "shell_tool = true" in toml_text

    # Claude Code normal mode with AC endpoint + MCP
    mode, _, model, _, endpoint, _, oauth = _settings(
        {
            "permission_mode": "normal",
            "instruction": "hello",
            "model": "claude-sonnet-4-5",
            "state_dir": str(state_dir),
            "channel": {
                "provider": "openai_compatible",
                "base_url": "https://openai.example.com/v1",
                "anthropic_base_url": "https://ac.example.com/",
                "api_key": "sk-ac-test",
            },
        }
    )
    assert mode == "normal"
    assert model == "claude-sonnet-4-5"
    assert endpoint == "https://ac.example.com"
    assert oauth == ""
    servers = _build_mcp_servers({"flux": {"url": "http://127.0.0.1:8801/mcp", "headers": {}}})
    assert servers["flux"]["type"] == "http"

    # Copilot AC-only endpoint fallback
    _, _, inference = copilot_model_settings(
        {
            "provider": "openai_compatible",
            "base_url": "",
            "anthropic_base_url": "https://ac.example.com",
            "api_key": "sk-ac-test",
        },
        "claude-sonnet-4-5",
    )
    assert inference["providers"][0]["type"] == "anthropic"
    assert inference["providers"][0]["base_url"] == "https://ac.example.com"


def test_codex_blank_wire_api_uses_responses_and_rejects_unknown_values(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    work_dir = tmp_path / "work"
    state_dir.mkdir()
    work_dir.mkdir()
    base = {
        "state_dir": str(state_dir),
        "cwd": str(work_dir),
        "model": "gpt-5",
        "channel": {
            "provider": "openai",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-openai-test",
            "wire_api": "",
        },
    }

    _, _, prov = _child_env(base, mode="normal")
    assert prov == "flux_sdk_provider"
    toml_text = (state_dir / "codex-home" / "config.toml").read_text(encoding="utf-8")
    assert 'wire_api = "responses"' in toml_text

    bad = {**base, "channel": {**base["channel"], "wire_api": "completions"}}
    with pytest.raises(ValueError, match="仅支持 responses"):
        _child_env(bad, mode="normal")
