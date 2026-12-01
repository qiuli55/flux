/**
 * 思考档位选择器（R2）。
 *
 * 用户可见值固定为 关闭 / 低 / 中 / 高，与执行 Agent、模型、权限模式放在输入栏旁的
 * 同一区域。是否可用、哪些档位可用、不支持的中文原因全部来自后端
 * GET /agent-runtime/thinking —— 前端不硬编码一张易过期的能力表。
 *
 * 不支持的组合直接禁用选择器并展示中文原因，绝不静默保留一个看起来已选中的档位。
 */
import type { ThinkingCapability, ThinkingLevel } from "../../api/types";
import {
  THINKING_LEVEL_LABELS,
  THINKING_LEVEL_VALUES,
} from "../../api/types";

interface Props {
  value: ThinkingLevel;
  /** 后端能力结论；null = 还没取到（按不可用处理，避免假装支持） */
  capability: ThinkingCapability | null;
  onChange: (value: ThinkingLevel) => void;
  disabled?: boolean;
  /** 无障碍名称；默认「思考档位」 */
  label?: string;
  showLabel?: boolean;
}

export function ThinkingLevelSelect({
  value,
  capability,
  onChange,
  disabled = false,
  label = "思考档位",
  showLabel = true,
}: Props) {
  const supported = Boolean(capability?.supported);
  const reason = capability
    ? capability.reason
    : "正在读取当前模型的思考档位能力…";
  const unavailable = new Set(
    (capability?.levels ?? [])
      .filter((option) => !option.available)
      .map((option) => option.value),
  );

  return (
    <span className="thinking-select-wrap">
      <label
        className={`perm-select${supported && !disabled ? "" : " is-disabled"}`}
        title={supported ? "思考档位：作用于下一次发送" : reason}
      >
        {showLabel ? <span className="perm-select-label">思考</span> : null}
        <select
          aria-label={label}
          value={value}
          disabled={disabled || !supported}
          onChange={(event) => onChange(event.target.value as ThinkingLevel)}
        >
          {THINKING_LEVEL_VALUES.map((level) => (
            <option
              key={level}
              value={level}
              disabled={!capability?.supported || unavailable.has(level)}
              title={
                unavailable.has(level)
                  ? reason
                  : `思考档位：${THINKING_LEVEL_LABELS[level]}`
              }
            >
              {THINKING_LEVEL_LABELS[level]}
            </option>
          ))}
        </select>
        <i className="perm-caret" aria-hidden="true">
          ⌄
        </i>
      </label>
      {!supported ? (
        <span className="perm-select-note" role="note">
          {reason}
        </span>
      ) : null}
    </span>
  );
}
