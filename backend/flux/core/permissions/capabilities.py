"""Runtime × 权限模式的权威能力判断（方案 B）。

方案 B 的要求：优先把 Flux 的四种权限模式透传给 CLI 原生受限模式；只有在该 runtime
**能以可验证方式执行**该模式时才允许设定 / 启动。没有可验证能力的 engine 必须用中文
拒绝，不得静默降级到「正常」或升级到更高权限。

本模块是这张能力表的唯一权威。新增 runtime 时必须在 `RUNTIME_PERMISSION_MODES`
显式登记：

- `dsh`：Flux 自身的 MCP 工具白名单 + 审批闸门执行四种模式，始终支持；
- `codex`：Plan 用原生 `sandbox=read-only`，Normal / Full / Unattended 走原生审批回调；
- `claude-code`：Plan 用 `--permission-mode plan` 并禁用写盘工具，其余模式走原生审批；
- `opencode`：Plan 在原生配置里 deny bash/edit/write，其余模式走原生 `permission.ask`。

未登记的 runtime（包括测试用假 runtime、未来尚未对齐的 engine）默认**不支持任何模式**：
fail-closed 比「按 normal 跑」安全。
"""

from __future__ import annotations

from flux.core.agent_runtime.runtimes.base import (
    ACP_RUNTIMES,
    DEFAULT_RUNTIME,
    RUNTIME_CLAUDE_CODE,
    RUNTIME_CODEX,
    RUNTIME_DSH,
    RUNTIME_OPENCODE,
)
from flux.core.permissions.modes import MODE_LABELS, normalize_mode
from flux.enums import PermissionMode
from flux.errors import ConflictError

#: 用户可见的顺序：Plan · 只读 / 正常 / 完全访问 / 免审核。
PERMISSION_MODE_ORDER: tuple[str, ...] = tuple(mode.value for mode in PermissionMode)
ALL_PERMISSION_MODES: frozenset[str] = frozenset(PERMISSION_MODE_ORDER)

#: runtime → 可验证执行的权限模式集合。未登记 = 不支持任何模式。
RUNTIME_PERMISSION_MODES: dict[str, frozenset[str]] = {
    RUNTIME_DSH: ALL_PERMISSION_MODES,
    RUNTIME_CODEX: ALL_PERMISSION_MODES,
    RUNTIME_OPENCODE: ALL_PERMISSION_MODES,
    RUNTIME_CLAUDE_CODE: ALL_PERMISSION_MODES,
    **dict.fromkeys(ACP_RUNTIMES, frozenset({PermissionMode.PLAN.value})),
}

_RUNTIME_LABELS: dict[str, str] = {
    RUNTIME_DSH: "内置 DSH",
    RUNTIME_CODEX: "Codex",
    RUNTIME_OPENCODE: "OpenCode",
    RUNTIME_CLAUDE_CODE: "Claude Code",
    "cursor": "Cursor",
    "antigravity": "Google Antigravity",
    "kiro": "Kiro",
    "copilot": "GitHub Copilot",
    "gemini": "Gemini CLI",
}


def runtime_label(runtime_id: str | None) -> str:
    """runtime 的用户可见名称；未知 runtime 直接展示标识，便于排查。"""
    value = str(runtime_id or DEFAULT_RUNTIME)
    return _RUNTIME_LABELS.get(value, value or "未知引擎")


def supported_permission_modes(runtime_id: str | None, *, sdk_only: bool = False) -> frozenset[str]:
    """该 runtime 能以可验证方式执行的模式集合；未知 runtime 为空。"""
    runtime = str(runtime_id or DEFAULT_RUNTIME)
    if sdk_only and runtime != RUNTIME_DSH:
        from flux.core.agent_runtime.runtimes.routing import FULL_CAPABILITY_SDK_RUNTIMES
        from flux.core.agent_runtime.runtimes.sdk import SDK_PROVIDERS

        if runtime == "gemini":
            return frozenset({"normal", "plan"})
        if runtime in FULL_CAPABILITY_SDK_RUNTIMES:
            return ALL_PERMISSION_MODES
        return frozenset({PermissionMode.PLAN.value}) if runtime in SDK_PROVIDERS else frozenset()
    return RUNTIME_PERMISSION_MODES.get(runtime, frozenset())


def supports_permission_mode(runtime_id: str | None, mode: str | None) -> bool:
    """该 runtime 能否执行该权限模式。"""
    return normalize_mode(mode) in supported_permission_modes(runtime_id)


def ensure_permission_mode_supported(
    runtime_id: str | None,
    mode: str | None,
    *,
    action: str = "setting",
    sdk_only: bool = False,
) -> str:
    """校验并返回规范化后的模式；不支持时抛出中文 `ConflictError`。

    `action` 只影响文案里的「本次权限设定未生效」/「本次运行未启动」，调用方不需要
    自己拼错误信息，避免英文底层异常透给用户。
    """
    normalized = normalize_mode(mode)
    supported = supported_permission_modes(runtime_id, sdk_only=sdk_only)
    if normalized in supported:
        return normalized

    label = runtime_label(runtime_id)
    verb = "本次运行未启动" if action == "running" else "本次权限设定未生效"
    if not supported:
        message = (
            f"当前执行 Agent（{label}）没有可验证的权限模式执行能力，{verb}。"
            "请先接入受支持的执行 Agent，或改用内置 DSH。"
        )
    else:
        mode_label = MODE_LABELS.get(normalized, normalized)
        supported_labels = "、".join(
            MODE_LABELS.get(value, value) for value in PERMISSION_MODE_ORDER if value in supported
        )
        message = (
            f"当前执行 Agent（{label}）不支持「{mode_label}」权限模式，{verb}。"
            f"该 Agent 支持：{supported_labels}。"
        )
    raise ConflictError(
        message,
        code="permission_mode_unsupported",
        details={
            "runtime": str(runtime_id or DEFAULT_RUNTIME),
            "mode": normalized,
            "supported_modes": sorted(supported),
            "action": action,
        },
    )


__all__ = [
    "ALL_PERMISSION_MODES",
    "PERMISSION_MODE_ORDER",
    "RUNTIME_PERMISSION_MODES",
    "ensure_permission_mode_supported",
    "runtime_label",
    "supported_permission_modes",
    "supports_permission_mode",
]
