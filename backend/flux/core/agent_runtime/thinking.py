"""思考档位（R2）：把「关闭 / 低 / 中 / 高」映射到各执行引擎的原生参数。

产品需求把用户可见取值固定为四个中文档位（关闭 / 低 / 中 / 高）。这里不臆造能力：
- 只有能由原生参数真正区分的档位才会被标记为可用；
- 当前 runtime / 模型不支持时，给出中文原因，由前端禁用选择器，后端在收到不支持
  的档位时中文拒绝（绝不静默丢弃用户选择）；
- 本模块是「是否支持、怎么映射、为什么不支持」的唯一权威来源，前端只消费它。

映射表（均为各官方 CLI / API 的原生参数）：

======================  ==========================================
runtime                 原生参数
======================  ==========================================
codex                   codex config `model_reasoning_effort`
                        （none / low / medium / high）
claude-code             `MAX_THINKING_TOKENS` 环境变量
                        （0=关闭 / 1024 / 4096 / 16384）
opencode                模型 options `reasoningEffort`
dsh（内置）             当前模型只有 thinking 开 / 关，无法区分低 / 中 / 高，
                        按「不支持档位」处理（中文说明）
======================  ==========================================

注意：时间线里的流式 `EVENT_THINKING` 是「模型正在思考」的过程展示，与本模块的
请求参数档位是两件事；本模块不读取也不改变任何事件展示。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from flux.core.agent_runtime.runtimes.base import (
    RUNTIME_CLAUDE_CODE,
    RUNTIME_CODEX,
    RUNTIME_DSH,
    RUNTIME_OPENCODE,
)
from flux.enums import StrEnum
from flux.errors import ValidationError

#: 未知 / 未来 runtime 的中文原因
UNKNOWN_RUNTIME_REASON = "当前执行引擎不支持思考档位"
#: 模型能力不支持时的中文原因
UNSUPPORTED_MODEL_REASON = "当前模型不支持思考档位"
#: 内置 DSH / DeepSeek 只有开/关，无法区分强度
DSH_REASON = "内置 DSH 当前模型只支持开启或关闭思考，暂不支持低 / 中 / 高档位"
#: 密钥库模型必须先选具体模型才能判断是否支持
NEED_MODEL_REASON = "请先选择具体模型后再设置思考档位"
#: 请求里出现了四个档位之外的字符串（如 turbo / ultra）：拒绝，不静默当「关闭」
UNKNOWN_LEVEL_REASON = "无法识别的思考档位"
#: 报错里回显用户输入的上限：超长 / 恶意输入不能撑爆日志与响应体。
MAX_ECHO_CHARS = 200


def _truncate_echo(value: object) -> object:
    """回显用截断：字符串超过 ``MAX_ECHO_CHARS`` 只保留前 N 个字符，其余原样。"""
    if not isinstance(value, str):
        return value
    return value[:MAX_ECHO_CHARS]


class ThinkingLevel(StrEnum):
    """用户可见的四个思考档位。"""

    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


#: 用户可见中文标签（不得把 none/low/medium/high 直接展示给用户）
THINKING_LEVEL_LABELS: dict[str, str] = {
    ThinkingLevel.NONE.value: "关闭",
    ThinkingLevel.LOW.value: "低",
    ThinkingLevel.MEDIUM.value: "中",
    ThinkingLevel.HIGH.value: "高",
}

ALL_LEVELS: tuple[str, ...] = (
    ThinkingLevel.NONE.value,
    ThinkingLevel.LOW.value,
    ThinkingLevel.MEDIUM.value,
    ThinkingLevel.HIGH.value,
)

#: Claude Code 的 `MAX_THINKING_TOKENS` 预算（官方支持用 0 关闭扩展思考）
_CLAUDE_THINKING_TOKENS: dict[str, str] = {
    ThinkingLevel.NONE.value: "0",
    ThinkingLevel.LOW.value: "1024",
    ThinkingLevel.MEDIUM.value: "4096",
    ThinkingLevel.HIGH.value: "16384",
}

#: 被视为「推理模型」的模型名特征（大小写不敏感）。命中才允许档位，避免对
#: 明确不支持 reasoning 参数的模型假装支持。
_REASONING_MODEL_HINTS: tuple[str, ...] = (
    "gpt-5",
    "gpt-6",
    "gpt-7",
    "codex",
    "o1",
    "o3",
    "o4",
    "claude",
    "sonnet",
    "opus",
    "haiku",
    "deepseek-reasoner",
    "reasoner",
    "reasoning",
)


@dataclass(frozen=True, slots=True)
class ThinkingCapability:
    """某个 runtime + 模型上的思考档位能力（后端权威结论）。"""

    runtime: str
    model: str
    supported: bool
    #: 可用的档位（只有原生参数能真正区分的才列在这里）
    levels: tuple[str, ...] = ()
    default: str = ThinkingLevel.NONE.value
    #: 不支持 / 部分可用时的中文说明；完全支持时为空串
    reason: str = ""
    #: 档位 → 原生参数的展示副本（便于核对「高」与「关闭」确实不同）
    native: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "runtime": self.runtime,
            "model": self.model,
            "supported": self.supported,
            "levels": [
                {
                    "value": value,
                    "label": THINKING_LEVEL_LABELS[value],
                    "available": value in self.levels,
                }
                for value in ALL_LEVELS
            ],
            "default": self.default,
            "reason": self.reason,
            "native": dict(self.native),
        }


def normalize_level(value: object) -> str:
    """把外部传入的档位规整成合法值；未知值按「关闭」处理（仅在请求未显式校验时使用）。"""
    text = str(value or "").strip().lower()
    return text if text in ALL_LEVELS else ThinkingLevel.NONE.value


def _looks_reasoning_model(model: str) -> bool:
    text = (model or "").strip().lower()
    if not text:
        return False
    return any(hint in text for hint in _REASONING_MODEL_HINTS)


def thinking_capability(runtime: str, model: str = "") -> ThinkingCapability:
    """返回该 runtime + 模型是否支持思考档位、支持哪些、如何映射。"""
    runtime_id = str(runtime or "").strip()
    model_id = str(model or "").strip()
    if runtime_id == RUNTIME_CODEX:
        # codex 的默认模型（未显式选择）是推理模型；显式选了非推理模型则禁用。
        supported = not model_id or _looks_reasoning_model(model_id)
        if not supported:
            return ThinkingCapability(runtime_id, model_id, False, reason=UNSUPPORTED_MODEL_REASON)
        return ThinkingCapability(
            runtime_id,
            model_id,
            True,
            levels=ALL_LEVELS,
            default=ThinkingLevel.NONE.value,
            native={level: f"model_reasoning_effort={level}" for level in ALL_LEVELS},
        )
    if runtime_id == RUNTIME_CLAUDE_CODE:
        # 未显式选模型 = Claude Code 自己的默认 Anthropic 模型，支持扩展思考。
        supported = not model_id or "claude" in model_id.lower()
        if not supported:
            return ThinkingCapability(runtime_id, model_id, False, reason=UNSUPPORTED_MODEL_REASON)
        return ThinkingCapability(
            runtime_id,
            model_id,
            True,
            levels=ALL_LEVELS,
            default=ThinkingLevel.NONE.value,
            native={
                level: f"MAX_THINKING_TOKENS={budget}"
                for level, budget in _CLAUDE_THINKING_TOKENS.items()
            },
        )
    if runtime_id == RUNTIME_OPENCODE:
        # OpenCode 的原生模型来自它自己的配置；没选具体模型就无法判断能力。
        if not model_id:
            return ThinkingCapability(runtime_id, model_id, False, reason=NEED_MODEL_REASON)
        if not _looks_reasoning_model(model_id):
            return ThinkingCapability(runtime_id, model_id, False, reason=UNSUPPORTED_MODEL_REASON)
        return ThinkingCapability(
            runtime_id,
            model_id,
            True,
            levels=ALL_LEVELS,
            default=ThinkingLevel.NONE.value,
            native={level: f"reasoningEffort={level}" for level in ALL_LEVELS},
        )
    if runtime_id == RUNTIME_DSH:
        return ThinkingCapability(runtime_id, model_id, False, reason=DSH_REASON)
    return ThinkingCapability(runtime_id, model_id, False, reason=UNKNOWN_RUNTIME_REASON)


def ensure_thinking_level_supported(
    runtime: str,
    model: str,
    requested: object,
    *,
    action: str = "setting",
) -> str:
    """校验用户选择的档位；不支持时抛中文 ValidationError，绝不静默降级。

    返回规范化后的档位。空值（None / 空白）沿用既有语义，等价于「关闭」；
    非空但不属于 关闭 / 低 / 中 / 高 的字符串（如 turbo、ultra）直接中文拒绝，
    不能把未知值偷偷折成「关闭」放行。`关闭` 在任何 runtime 上都能接受。
    """
    text = str(requested if requested is not None else "").strip().lower()
    if not text:
        return ThinkingLevel.NONE.value
    if text not in ALL_LEVELS:
        # 回显用户输入时截断到 200 字：消息与 details 用同一口径，短输入保持原样。
        raise ValidationError(
            f"无法{action}思考档位：{UNKNOWN_LEVEL_REASON}"
            f"「{text[:MAX_ECHO_CHARS]}」，只支持关闭 / 低 / 中 / 高",
            details={
                "runtime": runtime,
                "model": model,
                "requested": _truncate_echo(requested),
                "reason": UNKNOWN_LEVEL_REASON,
                "supported": False,
                "levels": list(ALL_LEVELS),
            },
        )
    level = text
    if level == ThinkingLevel.NONE.value:
        return level
    capability = thinking_capability(runtime, model)
    if capability.supported and level in capability.levels:
        return level
    reason = capability.reason or UNSUPPORTED_MODEL_REASON
    raise ValidationError(
        f"无法{action}思考档位：{reason}",
        details={
            "runtime": runtime,
            "model": model,
            "requested": level,
            "reason": reason,
            "supported": capability.supported,
            "levels": list(capability.levels),
        },
    )


def native_thinking_params(runtime: str, model: str, level: object) -> dict[str, str]:
    """把档位翻译成原生参数（仅在支持时返回；关闭也返回原生「关闭」值）。

    不支持的 runtime / 模型返回空字典——调用方不得据此伪造参数。
    """
    normalized = normalize_level(level)
    capability = thinking_capability(runtime, model)
    if not capability.supported or normalized not in capability.levels:
        return {}
    if runtime == RUNTIME_CODEX:
        return {"model_reasoning_effort": normalized}
    if runtime == RUNTIME_CLAUDE_CODE:
        return {"MAX_THINKING_TOKENS": _CLAUDE_THINKING_TOKENS[normalized]}
    if runtime == RUNTIME_OPENCODE:
        return {"reasoningEffort": normalized}
    return {}


__all__ = [
    "ALL_LEVELS",
    "DSH_REASON",
    "NEED_MODEL_REASON",
    "THINKING_LEVEL_LABELS",
    "ThinkingCapability",
    "ThinkingLevel",
    "UNKNOWN_RUNTIME_REASON",
    "UNKNOWN_LEVEL_REASON",
    "UNSUPPORTED_MODEL_REASON",
    "ensure_thinking_level_supported",
    "native_thinking_params",
    "normalize_level",
    "thinking_capability",
]
