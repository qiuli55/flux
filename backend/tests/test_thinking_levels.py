"""思考档位（R2）：原生参数映射、能力查询、API 校验。

产品要求：
- 用户可见值是 关闭 / 低 / 中 / 高；
- 「高」与「关闭」发出的原生参数必须不同；
- 当前 runtime / 模型不支持时中文拒绝（不得静默丢弃用户选择）；
- 内置 DSH 只有开/关，不伪造四个档位。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from flux.core.agent_runtime.runtimes.cli import _codex_config, _opencode_config
from flux.core.agent_runtime.thinking import (
    THINKING_LEVEL_LABELS,
    ensure_thinking_level_supported,
    native_thinking_params,
    thinking_capability,
)
from flux.errors import ValidationError

PREFIX = "/api/v1"


def _agent(client: TestClient, name: str, runtime: str) -> str:
    response = client.post(
        PREFIX + "/agents",
        json={"name": name, "role": "developer", "runtime": runtime, "permissions": []},
    )
    assert response.status_code == 200, response.text
    return str(response.json()["data"]["id"])


# ---------------------------------------------------------------- 兼容性


def test_thinking_levels_import_without_stdlib_strenum() -> None:
    """官方 CI 固定 Python 3.10，没有 `enum.StrEnum`；档位模块必须用 `flux.enums.StrEnum`。

    在本机 3.13 上直接导入会被标准库「兜住」而掩盖问题，故在子进程里先删掉
    `enum.StrEnum` 再导入，模拟 3.10 的真实行为。
    """
    code = "\n".join(
        [
            "import enum",
            "if hasattr(enum, 'StrEnum'):",
            "    del enum.StrEnum",
            # 先按应用启动顺序导入运行时空：thinking 与 dsh_runtime 互相引用，
            # 直接以 thinking 为入口会触发与本用例无关的循环导入。
            "import flux.core.agent_runtime.runtimes",
            "from flux.core.agent_runtime.thinking import ThinkingLevel",
            "from flux.enums import StrEnum",
            "assert issubclass(ThinkingLevel, StrEnum)",
            "assert [level.value for level in ThinkingLevel] == [",
            "    'none', 'low', 'medium', 'high'",
            "]",
        ]
    )
    backend_root = str(Path(__file__).resolve().parents[1])
    env = {
        **os.environ,
        "PYTHONPATH": backend_root + os.pathsep + os.environ.get("PYTHONPATH", ""),
    }
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        env=env,
    )
    assert completed.returncode == 0, completed.stderr


# ---------------------------------------------------------------- 能力表


def test_labels_are_the_four_required_chinese_values() -> None:
    assert [THINKING_LEVEL_LABELS[level] for level in ("none", "low", "medium", "high")] == [
        "关闭",
        "低",
        "中",
        "高",
    ]


def test_codex_high_and_none_map_to_different_native_params() -> None:
    high = native_thinking_params("codex", "gpt-5-codex", "high")
    none = native_thinking_params("codex", "gpt-5-codex", "none")
    assert high == {"model_reasoning_effort": "high"}
    assert none == {"model_reasoning_effort": "none"}
    assert high != none


def test_claude_high_and_none_use_different_thinking_budgets() -> None:
    high = native_thinking_params("claude-code", "claude-sonnet-4", "high")
    none = native_thinking_params("claude-code", "claude-sonnet-4", "none")
    assert high == {"MAX_THINKING_TOKENS": "16384"}
    assert none == {"MAX_THINKING_TOKENS": "0"}
    assert high != none


def test_opencode_maps_to_reasoning_effort() -> None:
    assert native_thinking_params("opencode", "openai/gpt-5", "medium") == {
        "reasoningEffort": "medium"
    }


def test_dsh_is_unsupported_with_chinese_reason() -> None:
    capability = thinking_capability("dsh", "deepseek-chat")
    assert capability.supported is False
    assert capability.levels == ()
    assert "只支持开启或关闭思考" in capability.reason
    # 不支持时不得伪造原生参数
    assert native_thinking_params("dsh", "deepseek-chat", "high") == {}


def test_unknown_runtime_is_unsupported() -> None:
    capability = thinking_capability("cursor", "")
    assert capability.supported is False
    assert capability.reason


def test_unsupported_model_is_disabled() -> None:
    capability = thinking_capability("codex", "gpt-4o")
    assert capability.supported is False
    assert capability.reason == "当前模型不支持思考档位"


def test_unknown_requested_level_is_rejected_not_silently_dropped() -> None:
    """未知档位（turbo / ultra）必须中文拒绝，不能折成「关闭」放行。

    这里用完整支持四个档位的 codex：拒绝来自「值本身不认识」，而不是引擎能力不足；
    若实现仍走 normalize_level，未知值会变成 none 并直接返回，本断言会失败。
    """
    for value in ("turbo", "ultra"):
        with pytest.raises(ValidationError) as excinfo:
            ensure_thinking_level_supported("codex", "gpt-5-codex", value, action="设置")
        assert "无法设置思考档位" in excinfo.value.message
        assert value in excinfo.value.message
        assert excinfo.value.details["requested"] == value
        assert excinfo.value.details["supported"] is False

    # 空值沿用既有语义：等价于「关闭」，不是未知档位。
    assert ensure_thinking_level_supported("codex", "gpt-5-codex", None) == "none"
    assert ensure_thinking_level_supported("codex", "gpt-5-codex", "") == "none"
    assert ensure_thinking_level_supported("codex", "gpt-5-codex", "   ") == "none"


def test_unknown_level_echo_is_truncated_to_200_chars() -> None:
    """未知档位回显用户输入时截断到 200 字，避免超长 / 恶意输入撑爆日志与响应。"""
    value = "turbo-" + "x" * 400
    with pytest.raises(ValidationError) as excinfo:
        ensure_thinking_level_supported("codex", "gpt-5-codex", value, action="设置")
    requested = excinfo.value.details["requested"]
    assert requested == value[:200]
    assert len(requested) == 200
    assert value[:200] in excinfo.value.message
    # 第 201 字及之后的内容不得出现在消息里。
    assert value[:201] not in excinfo.value.message
    assert value[200:] not in excinfo.value.message

    # 短输入行为不变：完整回显。
    with pytest.raises(ValidationError) as short:
        ensure_thinking_level_supported("codex", "gpt-5-codex", "turbo", action="设置")
    assert short.value.details["requested"] == "turbo"
    assert "turbo" in short.value.message


def test_known_level_unsupported_by_engine_is_rejected() -> None:
    """档位本身合法、但当前引擎（内置 DSH 只有开/关）不支持时也中文拒绝。"""
    with pytest.raises(ValidationError) as excinfo:
        ensure_thinking_level_supported("dsh", "", "high")
    assert "无法" in excinfo.value.message
    assert "只支持开启或关闭思考" in excinfo.value.message
    # 「关闭」在任何引擎上都可接受
    assert ensure_thinking_level_supported("dsh", "", "none") == "none"


# ---------------------------------------------------------------- API


def test_capability_endpoint_returns_chinese_labels(client: TestClient) -> None:
    response = client.get(
        PREFIX + "/agent-runtime/thinking", params={"runtime": "codex", "model": "gpt-5-codex"}
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["supported"] is True
    assert [item["label"] for item in data["levels"]] == ["关闭", "低", "中", "高"]
    assert data["native"]["high"] != data["native"]["none"]


def test_capability_endpoint_dsh_disabled(client: TestClient) -> None:
    response = client.get(PREFIX + "/agent-runtime/thinking", params={"runtime": "dsh"})
    data = response.json()["data"]
    assert data["supported"] is False
    assert "只支持开启或关闭思考" in data["reason"]


def test_create_task_persists_supported_thinking_level(client: TestClient) -> None:
    agent_id = _agent(client, "codex-thinker", "codex")
    response = client.post(
        PREFIX + "/tasks",
        json={
            "description": "用高思考档位执行",
            "agent_id": agent_id,
            "thinking_level": "high",
            "start": False,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["thinking_level"] == "high"


def test_create_task_rejects_unsupported_thinking_level(client: TestClient) -> None:
    response = client.post(
        PREFIX + "/tasks",
        json={"description": "内置 DSH 不支持高档位", "thinking_level": "high", "start": False},
    )
    assert response.status_code == 422
    body = response.json()
    assert "只支持开启或关闭思考" in body["message"]


def test_create_task_rejects_unknown_thinking_level_as_pydantic_422(
    client: TestClient,
) -> None:
    """未知档位由 Pydantic / 契约层（schema 是 Literal）拦下，返回通用 422。

    未知值到不了 ``ensure_thinking_level_supported``，所以消息是通用的
    「请求参数校验失败」，而不是能力层的中文档位说明。
    """
    response = client.post(
        PREFIX + "/tasks",
        json={"description": "未知档位", "thinking_level": "turbo", "start": False},
    )
    assert response.status_code == 422
    assert response.json()["message"] == "请求参数校验失败"


def test_set_thinking_level_endpoint(client: TestClient) -> None:
    agent_id = _agent(client, "claude-thinker", "claude-code")
    created = client.post(
        PREFIX + "/tasks",
        json={"description": "切换档位", "agent_id": agent_id, "start": False},
    ).json()["data"]
    task_id = created["id"]
    assert created["thinking_level"] == "none"

    high = client.post(PREFIX + f"/tasks/{task_id}/thinking-level", json={"level": "high"})
    assert high.status_code == 200, high.text
    assert high.json()["data"]["thinking_level"] == "high"
    assert high.json()["data"]["previous_level"] == "none"
    assert high.json()["data"]["effective_from"] == "next_message"

    rejected = client.post(PREFIX + f"/tasks/{task_id}/thinking-level", json={"level": "medium"})
    assert rejected.status_code == 200


def test_dsh_run_rejects_non_none_thinking_level(client: TestClient) -> None:
    response = client.post(
        PREFIX + "/dsh/runs",
        json={"instruction": "你好", "thinking_level": "high"},
    )
    assert response.status_code == 422
    assert "只支持开启或关闭思考" in response.json()["message"]


# ---------------------------------------------------------------- 原生配置落盘


def test_codex_config_contains_reasoning_effort() -> None:
    from flux.config import Settings

    settings = Settings(env="test", codex_provider="openai")
    high = _codex_config(
        "http://127.0.0.1:9/mcp",
        None,
        settings=settings,
        model="gpt-5-codex",
        thinking_level="high",
    )
    none = _codex_config(
        "http://127.0.0.1:9/mcp",
        None,
        settings=settings,
        model="gpt-5-codex",
        thinking_level="none",
    )
    assert 'model_reasoning_effort = "high"' in high
    assert 'model_reasoning_effort = "none"' in none
    assert high != none


def test_opencode_config_contains_reasoning_effort() -> None:
    high = json.loads(
        _opencode_config(
            "http://127.0.0.1:9/mcp",
            None,
            model="openai/gpt-5",
            thinking_level="high",
        )
    )
    level = high["provider"]["openai"]["models"]["gpt-5"]["options"]["reasoningEffort"]
    assert level == "high"
