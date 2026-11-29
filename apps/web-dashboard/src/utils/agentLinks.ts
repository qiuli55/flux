/**
 * Cursor / 谷歌 Antigravity 官方授权链接的客户端复核。
 *
 * 后端已经从官方 CLI 输出里挑过一轮白名单，但客户端在真正打开链接前必须再校验一次：
 * - 只接受 https；
 * - 严格拒绝任何 userinfo（`user:pass@`）；
 * - 用 `URL.hostname` 做精确域 / 合法子域匹配，而不是看整段 netloc。
 *
 * 后端 Antigravity 白名单只含 `accounts.google.com` / `antigravity.google`：
 * 不接受裸 `google.com`，因此 `sites.google.com` / `mail.google.com` 都会被拒绝。
 */

export type AgentKind = "cursor" | "antigravity";

export const AGENT_OFFICIAL_HOSTS: Record<AgentKind, readonly string[]> = {
  cursor: ["cursor.com", "cursor.sh"],
  antigravity: ["accounts.google.com", "antigravity.google"],
};

/** 与后端一致的权限模式提示：官方 CLI 没有可验证的只读 / 审批参数。 */
export const AGENT_PERMISSION_NOTICE =
  "Cursor / Antigravity 官方 CLI 暂未提供可验证的只读 / 审批参数：Flux 无法强制执行 Plan、正常、完全访问模式，只有「免审核」模式可以启动；其它模式会在启动时被拒绝。";

function hostMatches(hostname: string, domains: readonly string[]): boolean {
  const host = hostname.toLowerCase().replace(/\.$/, "");
  return domains.some((domain) => host === domain || host.endsWith(`.${domain}`));
}

/** 是否可以把该 URL 交给浏览器打开。 */
export function isOfficialAgentLoginUrl(kind: AgentKind, raw: string): boolean {
  if (!raw) return false;
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return false;
  }
  if (url.protocol !== "https:") return false;
  // 任何 userinfo 都拒绝：`https://cursor.com:443@example.invalid/` 真正主机不是官方域。
  if (url.username || url.password) return false;
  if (!url.hostname) return false;
  return hostMatches(url.hostname, AGENT_OFFICIAL_HOSTS[kind]);
}
