"""方案 B：runtime × 权限模式的权威能力判断与中文拒绝。

覆盖：
- 内置 DSH 与三个已接入 CLI 的四种模式都继续支持（原生透传不被误拒绝）；
- 未知 / 部分能力 runtime 在「设定」与「启动」两个入口都以中文拒绝；
- 拒绝后任务保持原权限模式，不静默降级 / 升级。
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.agent_runtime.runtimes.base import (
    RUNTIME_CLAUDE_CODE,
    RUNTIME_CODEX,
    RUNTIME_DSH,
    RUNTIME_OPENCODE,
)
from flux.core.agent_runtime.runtimes.service import TaskRunService
from flux.core.permissions.capabilities import (
    PERMISSION_MODE_ORDER,
    RUNTIME_PERMISSION_MODES,
    ensure_permission_mode_supported,
    supported_permission_modes,
    supports_permission_mode,
)
from flux.enums import PermissionMode
from flux.errors import ConflictError

PREFIX = "/api/v1"

ALL_MODES = {mode.value for mode in PermissionMode}


def test_known_runtimes_support_all_four_modes() -> None:
    """内置 DSH 由 Flux 闸门执行；三个 CLI 走已验证的原生透传，四种模式都不能被误拒绝。"""
    for runtime in (RUNTIME_DSH, RUNTIME_CODEX, RUNTIME_OPENCODE, RUNTIME_CLAUDE_CODE):
        assert supported_permission_modes(runtime) == ALL_MODES
        for mode in PERMISSION_MODE_ORDER:
            assert ensure_permission_mode_supported(runtime, mode) == mode


def test_unknown_runtime_is_rejected_in_chinese_without_downgrade() -> None:
    assert supported_permission_modes("cursor-future") == frozenset()
    assert not supports_permission_mode("cursor-future", "plan")

    with pytest.raises(ConflictError) as exc:
        ensure_permission_mode_supported("cursor-future", "plan", action="running")
    message = str(exc.value)
    assert "没有可验证的权限模式执行能力" in message
    assert "本次运行未启动" in message
    assert "not supported" not in message.lower()
    assert exc.value.code == "permission_mode_unsupported"
    assert exc.value.http_status == 409


def test_partial_runtime_rejects_only_unsupported_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(RUNTIME_PERMISSION_MODES, "fake-limited", frozenset({"normal", "full"}))

    assert ensure_permission_mode_supported("fake-limited", "normal") == "normal"
    assert ensure_permission_mode_supported("fake-limited", "full") == "full"

    with pytest.raises(ConflictError) as exc:
        ensure_permission_mode_supported("fake-limited", "plan")
    message = str(exc.value)
    assert "不支持「Plan · 只读」权限模式" in message
    assert "本次权限设定未生效" in message
    assert "正常、完全访问" in message
    # 拒绝信息里不能出现英文底层异常口径
    assert "unsupported" not in message.lower()


def test_run_start_rejects_unsupported_mode_before_starting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """起 Run 前就拒绝：任务不会进入 running，也不会换成未声明的模式继续跑。

    容器必须有真实的 `settings`：起 Run 前的权限校验要用它判断该 runtime 是否
    走 SDK 路径（`sdk_enabled_for`）。这里用默认 Settings（不启用 SDK），
    其余依赖保持空桩——拒绝发生在任何仓储 / 运行时被调用之前。
    """
    monkeypatch.setitem(RUNTIME_PERMISSION_MODES, RUNTIME_DSH, frozenset({"normal"}))
    task = SimpleNamespace(
        id=uuid.uuid4(),
        agent_id=None,
        confirmation=None,
        permission_mode="plan",
    )
    service = TaskRunService(SimpleNamespace(settings=Settings(env="test", log_level="WARNING")))

    with pytest.raises(ConflictError) as exc:
        asyncio.run(service.start(task))  # type: ignore[arg-type]
    assert "本次运行未启动" in str(exc.value)
    assert "Plan · 只读" in str(exc.value)


def test_create_task_rejects_mode_unsupported_by_runtime(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(RUNTIME_PERMISSION_MODES, RUNTIME_DSH, frozenset({"normal"}))
    response = client.post(
        f"{PREFIX}/tasks",
        json={"description": "只出计划", "permission_mode": "plan"},
    )
    assert response.status_code == 409
    message = response.json()["message"]
    assert "不支持「Plan · 只读」权限模式" in message
    assert "本次权限设定未生效" in message


def test_switch_rejection_keeps_previous_mode(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 先允许 plan 建任务，再把该 runtime 的能力收窄到只剩 plan。
    created = client.post(
        f"{PREFIX}/tasks",
        json={"description": "保持只读", "permission_mode": "plan"},
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["data"]["id"]

    monkeypatch.setitem(RUNTIME_PERMISSION_MODES, RUNTIME_DSH, frozenset({"plan"}))
    switched = client.post(f"{PREFIX}/tasks/{task_id}/permission-mode", json={"mode": "full"})
    assert switched.status_code == 409
    assert "不支持「完全访问」权限模式" in switched.json()["message"]

    # 不静默降级 / 升级：任务仍是用户原来的 plan。
    read_back = client.get(f"{PREFIX}/tasks/{task_id}").json()["data"]
    assert read_back["permission_mode"] == "plan"


def test_supported_switch_still_returns_new_mode(client: TestClient) -> None:
    created = client.post(f"{PREFIX}/tasks", json={"description": "正常切换"})
    task_id = created.json()["data"]["id"]
    switched = client.post(f"{PREFIX}/tasks/{task_id}/permission-mode", json={"mode": "unattended"})
    assert switched.status_code == 200, switched.text
    data = switched.json()["data"]
    assert data["permission_mode"] == "unattended"
    assert data["previous_mode"] == "normal"
