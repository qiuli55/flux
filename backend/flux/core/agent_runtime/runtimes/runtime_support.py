"""SDK 与运行时的公共底座：一次性 MCP 令牌、自定义 MCP 加载、双向审批裁决。

把不依赖特定 CLI 进程的通用能力集中到这里，供 `SdkRuntime` 直接复用，
也为后续逐步退役 `CliRuntime` 做好解耦。
"""

from __future__ import annotations

import uuid
from pathlib import PurePosixPath
from typing import Any

from flux.core.permissions.modes import PermissionMode, normalize_mode, scopes_for_mode
from flux.core.permissions.risk import (
    LEVEL_HIGH,
    LEVEL_LOW,
    LEVEL_PROTECTED,
    classify_command,
)
from flux.core.task_engine.approvals import (
    APPROVAL_KIND_HIGH_RISK,
    APPROVAL_KIND_PROTECTED,
    raise_approval,
    wait_for_approval,
)
from flux.core.virtual_workspace.path_guard import (
    ensure_not_flux_internal,
    ensure_not_git_internal,
    is_secret_path,
)
from flux.errors import AIOSError, ConfigurationError, NotFoundError, ValidationError
from flux.logging import get_logger

logger = get_logger(__name__)


async def issue_run_mcp_token(
    container: Any,
    *,
    agent_id: str | None,
    run_id: str,
    mode: str,
) -> tuple[str | None, str | None]:
    """为单次 SDK Run 签发一次性 Flux MCP 令牌（按权限模式收紧 scopes）。"""
    settings = getattr(container, "settings", None)
    if settings is None or not getattr(settings, "dsh_mcp_enabled", True):
        return None, None
    if not agent_id:
        return None, None
    token_service = getattr(container, "agent_tokens", None)
    if token_service is None:
        return None, None
    url = str(getattr(settings, "dsh_mcp_url", "") or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ConfigurationError(f"MCP 端点必须是 http(s) URL：{url!r}", details={"url": url})
    try:
        token, raw = await token_service.issue(
            agent_id=agent_id,
            scopes=scopes_for_mode(mode),
            label=f"flux-sdk:run:{run_id}",
        )
    except (ValidationError, NotFoundError):
        logger.warning("SDK MCP 令牌跳过签发：agent_id=%s 不在注册表中", agent_id)
        return None, None
    return str(token.id), raw


async def revoke_run_mcp_token(container: Any, token_id: str | None) -> None:
    """Run 终态时无条件吊销一次性 MCP 令牌（失败仅告警，不影响主流程）。"""
    if not token_id:
        return
    token_service = getattr(container, "agent_tokens", None)
    if token_service is None:
        return
    try:
        await token_service.revoke(token_id)
    except Exception:  # noqa: BLE001
        logger.warning("吊销 SDK MCP 令牌失败 token_id=%s", token_id, exc_info=True)


def custom_mcp_servers(container: Any) -> dict[str, dict[str, Any]]:
    """读取设置页添加、且探测通过的自定义 MCP 连接器（`{name: {url, ...}}`）。"""
    service = getattr(container, "mcp_connectors", None)
    if service is None:
        return {}
    try:
        servers = service.servers()
        return servers if isinstance(servers, dict) else {}
    except Exception:  # noqa: BLE001
        logger.warning("自定义 MCP 连接器读取失败，本次 SDK Run 跳过注入", exc_info=True)
        return {}


def _is_protected_path(raw_path: str) -> bool:
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return False
    if is_secret_path(cleaned):
        return True
    rel = PurePosixPath(cleaned.replace("\\", "/"))
    try:
        ensure_not_flux_internal(rel)
        ensure_not_git_internal(rel)
    except AIOSError:
        return True
    return False


async def approve_native_command(
    container: Any,
    *,
    runtime_id: str,
    run_id: str,
    command: str,
    mode: str,
) -> bool:
    """原生命令审批：与 Flux 风险分级和人工审批卡共用同一套裁决。"""
    if container is None or normalize_mode(mode) == PermissionMode.PLAN.value:
        return False
    run_repo = getattr(container, "run_repo", None)
    if run_repo is None:
        return False
    run = await run_repo.get(run_id)
    if run is None or run.task_id is None:
        logger.warning("SDK 审批找不到所属任务，按拒绝处理 run=%s cmd=%s", run_id, command[:120])
        return False
    task_id = uuid.UUID(str(run.task_id))

    report = classify_command(command)
    mode_value = normalize_mode(mode)
    if mode_value == PermissionMode.UNATTENDED.value:
        logger.warning(
            "sdk_approval.unattended_allow run=%s rule=%s level=%s command=%s",
            run_id,
            report.rule,
            report.level,
            command[:200],
        )
        return True
    if report.level == LEVEL_LOW:
        return True
    if report.level == LEVEL_HIGH and mode_value == PermissionMode.FULL.value:
        return True

    protected = report.level == LEVEL_PROTECTED
    record = await raise_approval(
        container,
        task_id=task_id,
        run_id=run_id,
        kind=APPROVAL_KIND_PROTECTED if protected else APPROVAL_KIND_HIGH_RISK,
        title="受保护操作 · 需要你确认" if protected else "高风险命令 · 需要你确认",
        detail=report.reason,
        meta={
            "command": command,
            "rule": report.rule,
            "source": f"{runtime_id}-sdk",
            "permission_mode": mode_value,
        },
    )
    outcome = await wait_for_approval(
        container,
        task_id=task_id,
        decision_id=str(record["id"]),
        run_id=run_id,
    )
    return outcome == "allowed"


async def evaluate_sdk_approval(
    container: Any,
    *,
    runtime_id: str,
    run_id: str,
    mode: str,
    payload: dict[str, Any],
) -> tuple[bool, str]:
    """统一裁决 SDK Worker 上报的 `approval_request`（fail-closed）。

    - `plan` 模式一律拒绝；
    - 涉及敏感密钥 / `.git` / Flux 内部目录路径一律拒绝；
    - 命令类走 Flux `approve_native_command`（复用风险分级与人工审批卡）；
    - 文件编辑类在 `full` / `unattended` 模式自动放行非受保护路径，在 `normal` 模式走审批卡。
    """
    normalized = normalize_mode(mode)
    if normalized == PermissionMode.PLAN.value:
        return False, "只读计划模式禁止执行写盘或命令"

    kind = str(payload.get("kind") or "tool").strip().lower()
    path = str(payload.get("path") or "").strip()
    command = str(payload.get("command") or "").strip()
    tool = str(payload.get("tool") or "").strip()
    summary = str(payload.get("summary") or "").strip()

    if path and _is_protected_path(path):
        return False, f"受保护路径禁止 Agent 修改：{path}"

    if kind == "command" or command:
        cmd_text = command or summary or tool or "unknown-command"
        allowed = await approve_native_command(
            container,
            runtime_id=runtime_id,
            run_id=run_id,
            command=cmd_text,
            mode=normalized,
        )
        return (True, "") if allowed else (False, "命令审批未通过")

    if kind in {"edit", "file"}:
        if normalized in (PermissionMode.FULL.value, PermissionMode.UNATTENDED.value):
            return True, ""
        label = f"编辑文件 {path or summary or tool}".strip()
        allowed = await approve_native_command(
            container,
            runtime_id=runtime_id,
            run_id=run_id,
            command=label,
            mode=normalized,
        )
        return (True, "") if allowed else (False, "文件编辑审批未通过")

    # 其他未知工具：full/unattended 放行非敏感操作，normal 走审批
    if normalized in (PermissionMode.FULL.value, PermissionMode.UNATTENDED.value):
        return True, ""
    label = summary or f"调用工具 {tool or kind}"
    allowed = await approve_native_command(
        container,
        runtime_id=runtime_id,
        run_id=run_id,
        command=label,
        mode=normalized,
    )
    return (True, "") if allowed else (False, "工具调用审批未通过")


__all__ = [
    "custom_mcp_servers",
    "evaluate_sdk_approval",
    "issue_run_mcp_token",
    "revoke_run_mcp_token",
]
