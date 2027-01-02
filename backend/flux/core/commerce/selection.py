"""来源解析与选择版本（内置模型实施单 §7.1）。

三种来源互斥：`native`（Agent 原生配置）、`byok`（本机密钥库）、`flux`（Flux 内置商品）。
本模块是**唯一**的来源判定入口：API 边界、任务服务、共享启动层都调它，避免各处各判一套。

关键约束（全部 fail-closed）：

- 参数混用直接拒绝：`flux` 禁止 `key_id`，`byok` 禁止商品 / 授权字段，`native` 禁止其它来源字段；
- 缺 `model_source` 的历史请求按原契约解释（有 `key_id` → byok，否则 native）；
- 缺来源却带商品 / 授权字段一律 `upgrade_required`——不能把「老端漏传」当成用户主动选内置；
- 任何解析失败立即抛错，绝不返回「空选择」让下游走默认配置（那等于静默换来源）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from flux.enums import ModelSource, SelectionState
from flux.errors import AIOSError, BadRequestError, ConflictError

#: 本机任务契约版本（`GET /api/v1/commerce/capabilities` 返回）
CONTRACT_VERSION = 1

#: 本机支持的来源（三者都支持，但 `flux` 是否可执行还要看运行后端）
SUPPORTED_SOURCES: tuple[str, ...] = (
    ModelSource.NATIVE.value,
    ModelSource.BYOK.value,
    ModelSource.FLUX.value,
)

#: 内置来源允许的商品字段；byok / native 必须为空
_COMMERCE_FIELDS = ("offer_id", "price_version")
#: 授权字段：只在执行（受理）阶段出现，选择切换阶段不允许
_GRANT_FIELDS = ("grant_id",)


def upgrade_required(message: str, *, details: dict[str, Any] | None = None) -> AIOSError:
    """老客户端缺少新字段时的统一错误（§7.1「返回 upgrade_required」）。"""
    return AIOSError(
        message,
        code="upgrade_required",
        http_status=409,
        details=details,
    )


def selection_changed(current: dict[str, Any]) -> AIOSError:
    """选择版本冲突：返回当前版本，客户端据此刷新后重新确认。"""
    return AIOSError(
        "模型选择已被另一处修改，请刷新后重新确认",
        code="selection_changed",
        http_status=409,
        details={"current_selection": current},
    )


@dataclass(frozen=True, slots=True)
class SelectionInput:
    """一次来源选择请求的原始字段（各入口共用的中间表示）。"""

    model: str = ""
    model_source: str | None = None
    key_id: str | None = None
    offer_id: str | None = None
    price_version: str | None = None
    grant_id: str | None = None
    expected_selection_revision: int | None = None
    selection_revision: int | None = None

    def commerce_fields(self) -> tuple[str, ...]:
        return tuple(
            name
            for name in (*_COMMERCE_FIELDS, *_GRANT_FIELDS)
            if (getattr(self, name) or "").strip()
        )


def resolve_source(payload: SelectionInput, *, allow_grant: bool = False) -> ModelSource:
    """解析并校验来源；返回权威来源枚举。

    `allow_grant=False`（切换 / 建任务草稿）时不允许出现 `grant_id`——授权只在真正发送时
    兑换，浏览与切换不冻结、不授权（§3 第 2 条）。
    """
    raw = (payload.model_source or "").strip().lower()
    if not raw:
        return _legacy_source(payload, allow_grant=allow_grant)
    try:
        source = ModelSource(raw)
    except ValueError as exc:
        raise BadRequestError(
            f"model_source 不是合法来源：{payload.model_source}",
            code="invalid_model_source",
            details={"model_source": payload.model_source, "allowed": list(SUPPORTED_SOURCES)},
        ) from exc
    _ensure_exclusive(source, payload, allow_grant=allow_grant)
    return source


def _legacy_source(payload: SelectionInput, *, allow_grant: bool) -> ModelSource:
    """缺来源的历史请求：按原契约（`model + api_key_id`）解释。"""
    if payload.commerce_fields():
        # 老端没有来源字段却带了商品 / 授权：绝不能猜成内置付费。
        raise upgrade_required(
            "请升级 Flux 客户端后再选择内置模型",
            details={"missing": "model_source", "fields": list(payload.commerce_fields())},
        )
    if allow_grant:
        return ModelSource.BYOK if (payload.key_id or "").strip() else ModelSource.NATIVE
    return ModelSource.BYOK if (payload.key_id or "").strip() else ModelSource.NATIVE


def _ensure_exclusive(source: ModelSource, payload: SelectionInput, *, allow_grant: bool) -> None:
    conflicts: list[str] = []
    if (not allow_grant or source is not ModelSource.FLUX) and (payload.grant_id or "").strip():
        conflicts.append("grant_id")
    if source is ModelSource.FLUX:
        if (payload.key_id or "").strip():
            conflicts.append("key_id")
        missing = [name for name in _COMMERCE_FIELDS if not (getattr(payload, name) or "").strip()]
        if missing:
            raise BadRequestError(
                "内置模型必须指定商品与报价版本",
                code="offer_required",
                details={"missing": missing},
            )
    elif source is ModelSource.BYOK:
        if (payload.key_id or "").strip() == "":
            raise BadRequestError(
                "自备模型必须指定本节点的密钥", code="key_required", details={"field": "key_id"}
            )
        conflicts += [name for name in _COMMERCE_FIELDS if (getattr(payload, name) or "").strip()]
    else:  # NATIVE
        if (payload.key_id or "").strip():
            conflicts.append("key_id")
        conflicts += [name for name in _COMMERCE_FIELDS if (getattr(payload, name) or "").strip()]
    if conflicts:
        raise BadRequestError(
            "模型来源参数不能混用",
            code="source_conflict",
            details={"model_source": source.value, "conflicting": sorted(set(conflicts))},
        )


def legacy_source_of(task: Any) -> ModelSource:
    """历史任务（无 `model_source`）的来源解释：有 key → byok，否则 native。

    绝不返回 `flux`：历史任务自动变成付费是最不能接受的回归（§5.3 第 4 条）。
    """
    source = getattr(task, "model_source", None)
    if source:
        try:
            return ModelSource(str(source))
        except ValueError:
            return ModelSource.NATIVE
    return ModelSource.BYOK if getattr(task, "api_key_id", None) is not None else ModelSource.NATIVE


def selection_state_of(task: Any) -> SelectionState:
    """任务选择状态；历史任务（字段为空）视为 ready（按原契约可用）。"""
    raw = str(getattr(task, "selection_state", None) or "").strip()
    if not raw:
        return SelectionState.READY
    try:
        return SelectionState(raw)
    except ValueError:
        return SelectionState.NEEDS_RESELECTION


def current_selection(task: Any) -> dict[str, Any]:
    """任务当前选择的投影（冲突响应与切换响应共用，不含任何密钥）。"""
    source = legacy_source_of(task)
    return {
        "model_source": source.value,
        "model": getattr(task, "model", None),
        "key_id": (str(task.api_key_id) if getattr(task, "api_key_id", None) is not None else None),
        "offer_id": getattr(task, "offer_id", None),
        "price_version": getattr(task, "price_version", None),
        "selection_revision": getattr(task, "selection_revision", None),
        "selection_state": selection_state_of(task).value,
    }


def selection_snapshot(
    *,
    source: ModelSource,
    model: str,
    key_id: str | None = None,
    offer_id: str | None = None,
    price_version: str | None = None,
    selection_revision: int | None = None,
    runtime: str = "",
    wire_api: str = "",
    permission_mode: str = "",
    thinking_level: str = "",
) -> dict[str, Any]:
    """本轮不可变选择快照：来源、商品、报价、选择版本与执行事实。

    不含授权原文、设备私钥、用户令牌或平台长期密钥——快照会随任务投影与 Run 落库。
    """
    return {
        "model_source": source.value,
        "model": (model or "").strip(),
        "key_id": key_id,
        "offer_id": offer_id,
        "price_version": price_version,
        "selection_revision": selection_revision,
        "runtime": runtime,
        "wire_api": wire_api,
        "permission_mode": permission_mode,
        "thinking_level": thinking_level,
    }


def ensure_selection_ready(task: Any) -> None:
    """启动前确认选择仍然有效；失效选择要求用户重选，不能自动回落成别的来源。"""
    state = selection_state_of(task)
    if state is SelectionState.READY:
        return
    raise ConflictError(
        "当前模型选择已失效，请重新选择后再发送",
        code="selection_changed",
        details={"current_selection": current_selection(task), "reason": state.value},
    )


__all__ = [
    "CONTRACT_VERSION",
    "SUPPORTED_SOURCES",
    "SelectionInput",
    "current_selection",
    "ensure_selection_ready",
    "legacy_source_of",
    "resolve_source",
    "selection_changed",
    "selection_snapshot",
    "selection_state_of",
    "upgrade_required",
]
