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

/** 等待 GitHub 授权超时文案（轮询次数用尽）。 */
export const GITHUB_POLL_TIMEOUT_MESSAGE =
  "等待 GitHub 授权超时，请重试或确认已在浏览器完成授权。";

/** 用户主动取消等待 GitHub 授权文案。 */
export const GITHUB_POLL_CANCELLED_MESSAGE = "已取消等待 GitHub 授权";

/** 轮询次数是否已用尽；用尽后应停止轮询并提示超时。 */
export function shouldTimeOutGitHubPolling(attempts: number, maxAttempts: number): boolean {
  return attempts >= maxAttempts;
}
