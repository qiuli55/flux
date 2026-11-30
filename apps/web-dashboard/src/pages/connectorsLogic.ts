/**
 * 连接器页的可测逻辑：分区、搜索、动作判定。
 *
 * 与 React 组件分开，避免把「不可用项不能假装可连接」「手动令牌只在发现不可用时出现」
 * 这类产品约束埋进 JSX 里。
 */
import type { McpConnector } from "../api/types";

export interface ConnectorGroups {
  connected: McpConnector[];
  needsAttention: McpConnector[];
  available: McpConnector[];
  unavailable: McpConnector[];
}

export type ConnectorAction = "oauth" | "manual" | "probe" | "github" | "none";

const OAUTH_MODES = new Set(["oauth", "dcr", "preregistered"]);

/**
 * 只允许把 https 授权地址交给浏览器打开。
 * 拒绝 http://、file://、javascript: 等协议，避免被服务端返回值带去执行本地资源。
 */
export function isSafeAuthorizationUrl(url: string | null | undefined): boolean {
  if (!url || !url.trim()) return false;
  try {
    const parsed = new URL(url.trim());
    return parsed.protocol === "https:" && parsed.hostname.length > 0;
  } catch {
    return false;
  }
}

/** 搜索命中：名称 / 说明 / URL。 */
export function matchesQuery(item: McpConnector, query: string): boolean {
  const keyword = query.trim().toLowerCase();
  if (!keyword) return true;
  return (
    item.name.toLowerCase().includes(keyword) ||
    item.description.toLowerCase().includes(keyword) ||
    (item.url ?? "").toLowerCase().includes(keyword)
  );
}

export function groupConnectors(items: McpConnector[], query = ""): ConnectorGroups {
  const visible = items.filter((item) => matchesQuery(item, query));
  return {
    connected: visible.filter((item) => item.status === "connected"),
    needsAttention: visible.filter(
      (item) => item.status === "needs_reauth" || item.status === "error",
    ),
    available: visible.filter(
      (item) =>
        item.status !== "connected" &&
        item.status !== "needs_reauth" &&
        item.status !== "error" &&
        item.available,
    ),
    unavailable: visible.filter((item) => !item.available || item.status === "unavailable"),
  };
}

/**
 * 主按钮动作：
 * - 不可用（Figma / 缺应用凭据）不提供任何连接动作；
 * - GitHub 仍是既有非 MCP 连接器，不在 Web 端发起 OAuth；
 * - OAuth 类走浏览器授权，手动令牌只在后端确认发现不可用时出现；
 * - 公开自定义 MCP 走重新探测。
 */
export function connectorAction(item: McpConnector): ConnectorAction {
  if (!item.available || item.status === "unavailable") return "none";
  if (item.id === "github" || item.action === "github") return "github";
  if (item.status === "connected") return "none";
  if (item.auth_mode === "manual" || item.manual_token_allowed) return "manual";
  if (OAUTH_MODES.has(item.auth_mode ?? "")) return "oauth";
  if (item.kind === "custom") return "probe";
  return "none";
}

/** 手动令牌入口条件：未连接且后端明确允许（OAuth 发现不可用）。 */
export function manualEntryAllowed(item: McpConnector): boolean {
  return item.status !== "connected" && item.manual_token_allowed === true;
}

/** 状态文案；不可用必须说明原因，不能只写「未连接」。 */
export function statusText(item: McpConnector): string {
  switch (item.status) {
    case "connected":
      return item.account ? `@${item.account} · 已连接` : "已连接";
    case "needs_reauth":
      return item.error || "授权已失效，请重新连接";
    case "needs_auth":
      return item.error || "需要完成授权后才能使用";
    case "error":
      return item.error || "连接不可用，请重新测试";
    case "unavailable":
      return item.error || item.unavailable_reason || "当前不可用";
    default:
      return item.description || "未连接";
  }
}

export function actionLabel(action: ConnectorAction, item: McpConnector): string {
  if (action === "oauth") return item.status === "connected" ? "" : "连接";
  if (action === "manual") return "手动填写令牌";
  if (action === "probe") return "重新测试";
  return "";
}
