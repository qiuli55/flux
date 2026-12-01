/**
 * 共享工作台的权限模式选择器。
 *
 * 四种模式的用户可见用词由产品需求指定（与手机端一致）：
 * Plan · 只读 / 正常 / 完全访问 / 免审核。Solo 任务执行、单 Agent 对话与
 * 「设置 → 执行 Agent」默认权限都复用这里的标签，避免各页面各叫一套。
 */
import type { PermissionMode } from "../../api/types";

export const PERMISSION_MODE_LABELS: Record<PermissionMode, string> = {
  plan: "Plan · 只读",
  normal: "正常",
  full: "完全访问",
  unattended: "免审核",
};

export const PERMISSION_MODE_OPTIONS: {
  value: PermissionMode;
  label: string;
  hint: string;
}[] = [
  {
    value: "plan",
    label: PERMISSION_MODE_LABELS.plan,
    hint: "只读上下文并产出计划；不执行 shell、不改代码。",
  },
  {
    value: "normal",
    label: PERMISSION_MODE_LABELS.normal,
    hint: "正常执行；高风险命令会停下来等你允许。",
  },
  {
    value: "full",
    label: PERMISSION_MODE_LABELS.full,
    hint: "跳过逐步审批；受保护对象仍需逐次确认。",
  },
  {
    value: "unattended",
    label: PERMISSION_MODE_LABELS.unattended,
    hint: "全部自动放行，适合明确离开设备时使用。",
  },
];

interface Props {
  value: PermissionMode;
  onChange: (value: PermissionMode) => void;
  disabled?: boolean;
  /** 无障碍名称；默认「权限模式」 */
  label?: string;
  /** 顶部或设置页里可以只显示开关，不显示「权限」前缀 */
  showLabel?: boolean;
}

export function PermissionModeSelect({
  value,
  onChange,
  disabled = false,
  label = "权限模式",
  showLabel = true,
}: Props) {
  const current = PERMISSION_MODE_OPTIONS.find((option) => option.value === value);
  return (
    <label
      className={`perm-select${disabled ? " is-disabled" : ""}`}
      title={current?.hint}
    >
      {showLabel ? <span className="perm-select-label">权限</span> : null}
      <select
        aria-label={label}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value as PermissionMode)}
      >
        {PERMISSION_MODE_OPTIONS.map((option) => (
          <option key={option.value} value={option.value} title={option.hint}>
            {option.label}
          </option>
        ))}
      </select>
      <i className="perm-caret" aria-hidden="true">
        ⌄
      </i>
    </label>
  );
}
