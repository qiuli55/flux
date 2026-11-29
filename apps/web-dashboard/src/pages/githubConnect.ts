/** 设置页「连接器」的纯展示/轮询判断，便于单测。 */
import type { GitHubStatus } from "../api/types";

/** 账户展示文案：未连接固定提示，已连接优先 `@login（name）`。 */
export function githubStatusLabel(status: GitHubStatus | null): string {
  if (!status?.logged_in) return "未连接";
  const login = (status.login ?? "").trim();
  const name = (status.name ?? "").trim();
  if (!login) return "已连接";
  return !name || name === login ? `@${login}` : `@${login}（${name}）`;
}

/** 轮询到已连接就停止；后端不可用时状态为 null，继续等。 */
export function shouldStopGitHubPolling(status: GitHubStatus | null): boolean {
  return Boolean(status?.logged_in);
}
