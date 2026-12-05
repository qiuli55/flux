/**
 * Flux 欢迎视图的纯逻辑：CSP / nonce / 动作白名单 / HTML 转义。
 *
 * 刻意不 import `vscode`，这样可以直接用 `node --test` 覆盖，
 * 不会依赖真实的 VS Code 窗口。
 */

import * as crypto from "crypto";

/** 欢迎页只接受这四个动作；其它动作一律忽略。 */
export const WELCOME_ACTIONS = ["openFolder", "healthCheck", "setServer", "openDesktop"] as const;

export type WelcomeAction = (typeof WELCOME_ACTIONS)[number];

export interface WelcomeActionSpec {
  action: WelcomeAction;
  mark: string;
  label: string;
  detail: string;
  primary?: boolean;
}

export const WELCOME_ACTION_BUTTONS: readonly WelcomeActionSpec[] = [
  {
    action: "openFolder",
    mark: "▸",
    label: "打开文件夹 / 项目",
    detail: "选择要编辑的代码目录",
    primary: true,
  },
  {
    action: "healthCheck",
    mark: "⟳",
    label: "检查连接",
    detail: "重新探测 Flux 后端",
  },
  {
    action: "setServer",
    mark: "⚙",
    label: "设置服务器地址",
    detail: "自定义 Flux 后端地址",
  },
  {
    action: "openDesktop",
    mark: "⌂",
    label: "回到 Flux 桌面端",
    detail: "切回原生桌面客户端",
  },
];

export function isWelcomeAction(value: unknown): value is WelcomeAction {
  return typeof value === "string" && (WELCOME_ACTIONS as readonly string[]).includes(value);
}

/**
 * 解析 webview 发来的消息；只返回白名单内的动作。
 * 返回 null 表示忽略（消息形状不对或动作不在白名单）。
 */
export function parseWelcomeAction(message: unknown): WelcomeAction | null {
  if (typeof message !== "object" || message === null) {
    return null;
  }
  const record = message as { type?: unknown; action?: unknown };
  if (record.type !== "action") {
    return null;
  }
  return isWelcomeAction(record.action) ? record.action : null;
}

/**
 * 生成 CSP nonce。使用 Node 扩展宿主可用的 crypto.randomBytes，
 * 不再使用可预测的 Math.random()。
 */
export function makeNonce(byteLength = 16): string {
  return crypto.randomBytes(byteLength).toString("hex");
}

/** 欢迎页 CSP：默认全禁，样式只允许扩展来源 + 内联，脚本只允许带 nonce 的标签。 */
export function buildCsp(cspSource: string, nonce: string): string {
  return [
    "default-src 'none'",
    `style-src ${cspSource} 'unsafe-inline'`,
    `script-src 'nonce-${nonce}'`,
  ].join("; ");
}

/** 把任意字符串安全地放进 HTML 文本 / 属性中。 */
export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** 生成单个动作按钮；所有动态文案都经过 escapeHtml。 */
export function renderActionButton(spec: WelcomeActionSpec): string {
  const className = spec.primary ? "action primary" : "action";
  return `<button class="${className}" data-action="${escapeHtml(spec.action)}">
      <span class="mark">${escapeHtml(spec.mark)}</span>
      <span class="label">${escapeHtml(spec.label)}<small>${escapeHtml(spec.detail)}</small></span>
    </button>`;
}

export function renderActionButtons(specs: readonly WelcomeActionSpec[] = WELCOME_ACTION_BUTTONS): string {
  return specs.map(renderActionButton).join("\n");
}
