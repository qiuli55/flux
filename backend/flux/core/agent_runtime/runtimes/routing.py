"""细粒度 Runtime × 渠道 × 权限路由表与每轮执行快照（SDK 渐进迁移底座）。

把原先粗粒度的节点级 `FLUX_AGENT_SDK_ONLY` 拆成按 Agent 启用（`FLUX_SDK_ENABLED_RUNTIMES`）：
- `FLUX_AGENT_SDK_ONLY=1` 仍完全兼容（等价于全部已接入 SDK 的 runtime）；
- `FLUX_SDK_ENABLED_RUNTIMES=opencode,codex` 允许逐个 Agent 灰度切换，未切到的继续走原路径；
- 每轮启动前生成不可变 `execution_snapshot` 落库，确保中途切换模型只影响下一轮，
  并可追溯计费与账号来源。
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from flux.core.agent_runtime.model_catalog import SUBSCRIPTION_RUNTIMES
from flux.core.agent_runtime.runtimes.base import (
    CLI_RUNTIMES,
    DEFAULT_RUNTIME,
    RUNTIME_CLAUDE_CODE,
    RUNTIME_CODEX,
    RUNTIME_OPENCODE,
    ModelChannel,
)

#: 已完成全权限模式 + MCP 注入对齐的 SDK runtime（开放全权限模式）
FULL_CAPABILITY_SDK_RUNTIMES: frozenset[str] = frozenset(
    {
        RUNTIME_OPENCODE,
        RUNTIME_CODEX,
        RUNTIME_CLAUDE_CODE,
        "antigravity",
        "cursor",
        "copilot",
    }
)

#: 运行时来源分类（供诊断页透明展示）
SDK_RUNTIME_SOURCES: dict[str, str] = {
    RUNTIME_OPENCODE: "embedded",
    RUNTIME_CODEX: "sdk-managed-binary",
    RUNTIME_CLAUDE_CODE: "sdk-managed-binary",
    "copilot": "sdk-inprocess",
    "antigravity": "sdk-inprocess",
    "gemini": "sdk-inprocess",
    "cursor": "sdk-managed-binary",
}


def parse_sdk_enabled_runtimes(settings: Any) -> frozenset[str]:
    """解析当前节点启用了官方 SDK 的外部 runtime 集合。"""
    from flux.core.agent_runtime.runtimes.sdk import SDK_PROVIDERS

    all_sdk = frozenset(SDK_PROVIDERS)
    if getattr(settings, "agent_sdk_only", False):
        return all_sdk
    raw = str(getattr(settings, "sdk_enabled_runtimes", "") or "").strip()
    if not raw:
        return frozenset()
    tokens = [item.strip().lower() for item in raw.split(",") if item.strip()]
    if any(token in {"*", "all"} for token in tokens):
        return all_sdk
    return frozenset(token for token in tokens if token in all_sdk)


def sdk_enabled_for(settings: Any, runtime_id: str | None) -> bool:
    """判定指定 runtime 在当前节点是否走官方 SDK 执行路径。"""
    name = str(runtime_id or DEFAULT_RUNTIME).strip().lower()
    if name == DEFAULT_RUNTIME:
        return False
    if getattr(settings, "agent_sdk_only", False):
        return True
    return name in parse_sdk_enabled_runtimes(settings)


def execution_backend_for(settings: Any, runtime_id: str | None) -> str:
    """返回该 runtime 当前会落入的执行后端：dsh / sdk / legacy_cli。"""
    name = str(runtime_id or DEFAULT_RUNTIME).strip().lower()
    if name == DEFAULT_RUNTIME:
        return "dsh"
    if name not in CLI_RUNTIMES:
        return "none"
    return "sdk" if sdk_enabled_for(settings, name) else "legacy_cli"


def resolve_node_binary(settings: Any) -> str | None:
    """解析供 OpenCode SDK 使用的 Node 24+ 可执行文件。"""
    configured = str(getattr(settings, "node_binary", "") or "").strip()
    if configured:
        path = Path(configured).expanduser()
        return str(path) if path.is_file() else None
    return shutil.which("node")


def build_execution_snapshot(
    *,
    execution_backend: str,
    runtime_id: str,
    agent_id: str | None,
    model: str,
    permission_mode: str,
    thinking_level: str = "",
    channel: ModelChannel | None = None,
    sdk_version: str | None = None,
) -> dict[str, Any]:
    """构建本轮不可变执行快照（不含任何密钥明文）。"""
    source_kind = "native"
    provider = ""
    key_id = ""
    label = ""
    account_identity = ""
    endpoint_kind = "default"
    endpoint = ""
    protocol = "native"

    if channel is not None:
        provider = (channel.provider or "").strip().lower()
        key_id = channel.key_id or ""
        label = channel.label or ""
        account_identity = (channel.account_identity or "")[:16]
        if provider in SUBSCRIPTION_RUNTIMES:
            source_kind = "subscription"
            protocol = "subscription"
        else:
            source_kind = "key_vault"
            openai_url = (channel.base_url or "").strip()
            ac_url = (channel.anthropic_base_url or "").strip()
            if runtime_id == RUNTIME_CLAUDE_CODE or (provider == "anthropic" and not openai_url):
                endpoint_kind = "ac"
                endpoint = ac_url or openai_url
                protocol = "messages"
            elif not openai_url and ac_url:
                endpoint_kind = "ac"
                endpoint = ac_url
                protocol = "messages"
            elif provider == "gemini":
                endpoint_kind = "default"
                endpoint = openai_url
                protocol = "gemini"
            else:
                endpoint_kind = "openai" if openai_url else "default"
                endpoint = openai_url
                protocol = (channel.wire_api or "").strip().lower() or (
                    "responses" if runtime_id == RUNTIME_CODEX else "chat"
                )

    return {
        "execution_backend": execution_backend,
        "runtime": runtime_id,
        "runtime_source": SDK_RUNTIME_SOURCES.get(runtime_id, execution_backend),
        "agent_id": agent_id or "",
        "model": (model or "").strip(),
        "permission_mode": permission_mode,
        "thinking_level": thinking_level or "none",
        "source_kind": source_kind,
        "provider": provider,
        "key_id": key_id,
        "label": label,
        "account_identity": account_identity,
        "protocol": protocol,
        "endpoint_kind": endpoint_kind,
        "endpoint": endpoint,
        "sdk_version": (sdk_version or "").strip() or None,
        "runtime_binding": {
            "runtime_id": runtime_id,
            "execution_backend": execution_backend,
            "sdk_version": (sdk_version or "").strip() or None,
        },
    }


def sdk_runtime_info(settings: Any, runtime_id: str | None) -> dict[str, Any]:
    """返回指定 runtime 的路由与 SDK 实测事实（供 Agent 诊断页展示）。"""
    from flux.core.agent_runtime.runtimes.sdk import inspect_sdk

    name = str(runtime_id or DEFAULT_RUNTIME).strip().lower()
    backend = execution_backend_for(settings, name)
    if name == DEFAULT_RUNTIME:
        return {
            "execution_backend": backend,
            "runtime_source": "builtin-sdk",
            "sdk_version": "",
            "sdk_ready": True,
            "sdk_state": "ready",
            "sdk_reason": "builtin_runtime",
        }
    if backend != "sdk":
        return {
            "execution_backend": backend,
            "runtime_source": "legacy-cli",
            "sdk_version": "",
            "sdk_ready": False,
            "sdk_state": "not_routed",
            "sdk_reason": "runtime_not_routed_to_sdk",
        }
    inspection = inspect_sdk(name)
    return {
        "execution_backend": backend,
        "runtime_source": SDK_RUNTIME_SOURCES.get(name, "sdk"),
        "sdk_version": inspection.sdk_version or "",
        "sdk_ready": inspection.ready,
        "sdk_state": inspection.state,
        "sdk_reason": inspection.reason_code,
    }


__all__ = [
    "FULL_CAPABILITY_SDK_RUNTIMES",
    "SDK_RUNTIME_SOURCES",
    "build_execution_snapshot",
    "execution_backend_for",
    "parse_sdk_enabled_runtimes",
    "resolve_node_binary",
    "sdk_enabled_for",
    "sdk_runtime_info",
]
