"""执行设置目录（GET /execution/catalog）。

按「执行 Agent → 来源 → 模型」三层组织，只做聚合，不另造能力口径：

- 执行 Agent：产品五个（Claude / Codex / OpenCode / Cursor / Antigravity）顺序固定；
  `settings.dsh_enabled` 为真时追加内置 DSH（审阅 C7：不写死五项、不隐藏已启用的 DSH）。
- 来源：每个已登录（含授权失效仍应可见）的订阅账号一栏；密钥库里每把已启用且
  与 runtime 协议兼容的密钥一栏。停用密钥不出现。
- 模型：来源不可选时仍返回，由 `status` 标记不可选，不删模型。
- 思考：直接复用 `thinking_capability(runtime, model).to_dict()`（none/low/medium/high），
  不在这里发明第二套枚举；未知能力返回 `supported=false` + 中文 `reason`。

Cursor / Antigravity 的运行时由 BE-04 实现，本包只把它们标成 `unsupported` 并保留在
列表里，不省略（AC-EX-010 / AC-G-008）。
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from flux.core.agent_runtime.claude_account import ClaudeAccountService
from flux.core.agent_runtime.codex_account import CodexAccountService
from flux.core.agent_runtime.model_catalog import (
    KeyEntry,
    default_model_for_runtime,
    models_for_runtime,
    supports_provider,
)
from flux.core.agent_runtime.runtimes.base import (
    RUNTIME_CLAUDE_CODE,
    RUNTIME_CODEX,
    RUNTIME_DSH,
    RUNTIME_OPENCODE,
)
from flux.core.agent_runtime.thinking import thinking_capability
from flux.errors import BadRequestError

if TYPE_CHECKING:
    from flux.config import Settings
    from flux.container import Container

#: 产品固定的五个执行 Agent（展示顺序即此顺序）
PRODUCT_AGENTS: tuple[tuple[str, str, str], ...] = (
    ("claude", "Claude", RUNTIME_CLAUDE_CODE),
    ("codex", "Codex", RUNTIME_CODEX),
    ("opencode", "OpenCode", RUNTIME_OPENCODE),
    ("cursor", "Cursor", "cursor"),
    ("antigravity", "Antigravity", "antigravity"),
)
DSH_AGENT: tuple[str, str, str] = ("dsh", "DSH", RUNTIME_DSH)

#: 本包尚未实现运行时的 Agent：始终返回，但标记为不可用
_UNSUPPORTED_RUNTIMES: frozenset[str] = frozenset({"cursor", "antigravity"})

_AVAILABLE = "available"
_NOT_INSTALLED = "not_installed"
_UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class ExecutionAgent:
    key: str
    display_name: str
    runtime: str

    @property
    def implemented(self) -> bool:
        return self.runtime not in _UNSUPPORTED_RUNTIMES


def catalog_agent_keys(settings: Settings) -> tuple[str, ...]:
    """当前服务端可展示的执行 Agent 键（顺序固定；DSH 仅在启用时追加）。"""
    keys = [item[0] for item in PRODUCT_AGENTS]
    if settings.dsh_enabled:
        keys.append(DSH_AGENT[0])
    return tuple(keys)


def _descriptor(key: str) -> ExecutionAgent:
    for item in (*PRODUCT_AGENTS, DSH_AGENT):
        if item[0] == key:
            return ExecutionAgent(*item)
    raise BadRequestError(f"不支持的执行 Agent：{key}", details={"agent": key})


def _select_agents(settings: Settings, agent: str | None) -> list[ExecutionAgent]:
    allowed = catalog_agent_keys(settings)
    wanted = (agent or "").strip().lower()
    if not wanted:
        return [_descriptor(key) for key in allowed]
    if wanted not in allowed:
        raise BadRequestError(
            f"不支持的执行 Agent：{agent}",
            details={"agent": agent, "allowed": list(allowed)},
        )
    return [_descriptor(wanted)]


def runtime_binary_found(settings: Settings, runtime: str) -> bool:
    """该 runtime 在本机的命令行是否存在（测试可 monkeypatch 此函数）。"""
    if runtime == RUNTIME_CLAUDE_CODE:
        binary = ClaudeAccountService(settings).binary_path()
    elif runtime == RUNTIME_CODEX:
        binary = CodexAccountService(settings).binary_path()
    elif runtime == RUNTIME_OPENCODE:
        binary = (os.environ.get("FLUX_OPENCODE_CLI_BINARY") or "").strip() or "opencode"
    else:
        return True
    return shutil.which(binary) is not None


def _availability(settings: Settings, agent: ExecutionAgent) -> tuple[str, str | None]:
    if not agent.implemented:
        return _UNSUPPORTED, f"{agent.display_name} 当前不可用"
    if agent.runtime == RUNTIME_DSH:
        if not (settings.dsh_model or "").strip():
            return _NOT_INSTALLED, "内置 DSH 尚未配置默认模型"
        return _AVAILABLE, None
    if not runtime_binary_found(settings, agent.runtime):
        return _NOT_INSTALLED, f"当前设备未安装 {agent.display_name} 命令行"
    return _AVAILABLE, None


def _agent_id_for_runtime(handles: list[Any], runtime: str) -> str | None:
    """若已有本地（非 external）档案使用该 runtime，返回其 canonical UUID。"""
    for handle in handles:
        spec = getattr(handle, "spec", None)
        if spec is None:
            continue
        if str(getattr(spec, "kind", "local")) == "external":
            continue
        if str(getattr(spec, "runtime", "")) == runtime:
            return str(handle.id)
    return None


def _expires_at_past(value: object) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        expires = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= datetime.now(timezone.utc)


def _model_entries(
    runtime: str,
    models: list[str] | tuple[str, ...],
    default: str,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for model in models:
        model_id = str(model or "").strip()
        if not model_id:
            continue
        entries.append(
            {
                "model": model_id,
                "display_name": model_id,
                "is_default": bool(default) and model_id == default,
                # 思考能力直接复用 main 的唯一权威模块，不另造 none/toggle/levels/unknown。
                "thinking": thinking_capability(runtime, model_id).to_dict(),
            }
        )
    return entries


def _account_models(settings: Settings, runtime: str) -> list[dict[str, Any]]:
    return _model_entries(
        runtime,
        models_for_runtime(settings, runtime),
        default_model_for_runtime(settings, runtime),
    )


def _codex_account_sources(container: Container) -> list[dict[str, Any]]:
    settings = container.settings
    models = _account_models(settings, RUNTIME_CODEX)
    sources: list[dict[str, Any]] = []
    for account in container.codex_account.list_accounts():
        if not account.get("logged_in"):
            continue
        expired = bool(account.get("expired")) or _expires_at_past(account.get("expires_at"))
        sources.append(
            {
                "source_id": f"account:{account['account_id']}",
                "kind": "subscription_account",
                "display_name": account.get("email") or "ChatGPT 账号",
                "status": "auth_expired" if expired else "logged_in",
                "status_reason": "订阅授权已过期，请重新登录" if expired else None,
                "fix_route": "me/subscriptions/codex",
                "models": models,
            }
        )
    return sources


def _claude_account_sources(container: Container) -> list[dict[str, Any]]:
    settings = container.settings
    models = _account_models(settings, RUNTIME_CLAUDE_CODE)
    sources: list[dict[str, Any]] = []
    for account in container.claude_account.list_accounts():
        if not account.get("logged_in"):
            continue
        sources.append(
            {
                "source_id": f"account:{account['account_id']}",
                "kind": "subscription_account",
                "display_name": "Claude 订阅",
                "status": "logged_in",
                "status_reason": None,
                "fix_route": "me/subscriptions/claude",
                "models": models,
            }
        )
    return sources


def _probe_status(entry: KeyEntry) -> str:
    probe = entry.last_probe or {}
    if not probe:
        return "unprobed"
    return "probe_passed" if probe.get("ok") else "probe_failed"


def _key_source(settings: Settings, runtime: str, entry: KeyEntry) -> dict[str, Any]:
    status = _probe_status(entry)
    probe = entry.last_probe or {}
    if status == "probe_failed":
        reason: str | None = "最近一次连通性检查未通过"
    elif status == "unprobed":
        reason = "尚未检查连通性"
    else:
        reason = None
    return {
        "source_id": f"key:{entry.id}",
        "kind": "api_key",
        "display_name": entry.name,
        "status": status,
        "status_reason": reason,
        "last_probe_at": probe.get("checked_at"),
        "fix_route": f"me/keys/{entry.id}",
        # 来源不可选时模型仍返回，由 status 标记不可选。
        "models": _model_entries(
            runtime,
            entry.models,
            default_model_for_runtime(settings, runtime),
        ),
    }


async def build_execution_catalog(container: Container, agent: str | None = None) -> dict[str, Any]:
    """组装执行设置目录；`agent` 非法时抛 400（中文）。"""
    settings = container.settings
    selected = _select_agents(settings, agent)
    handles = container.agents.list()
    key_entries = await container.key_vault.catalog_entries(enabled_only=True)

    agents: list[dict[str, Any]] = []
    for item in selected:
        availability, unavailable_reason = _availability(settings, item)
        sources: list[dict[str, Any]] = []
        if item.implemented:
            if item.runtime == RUNTIME_CODEX:
                sources.extend(_codex_account_sources(container))
            elif item.runtime == RUNTIME_CLAUDE_CODE:
                sources.extend(_claude_account_sources(container))
            # 密钥来源按 runtime 协议兼容性过滤；停用密钥已在查询层排除。
            sources.extend(
                _key_source(settings, item.runtime, entry)
                for entry in key_entries
                if supports_provider(item.runtime, entry.provider)
            )
        agents.append(
            {
                "agent": item.key,
                "display_name": item.display_name,
                "runtime": item.runtime,
                "agent_id": _agent_id_for_runtime(handles, item.runtime),
                "availability": availability,
                "unavailable_reason": unavailable_reason,
                "sources": sources,
            }
        )

    return {
        "agents": agents,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


__all__ = [
    "DSH_AGENT",
    "PRODUCT_AGENTS",
    "build_execution_catalog",
    "catalog_agent_keys",
    "runtime_binary_found",
]
