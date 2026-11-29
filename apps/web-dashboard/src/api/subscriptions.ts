/**
 * 订阅与账号 API：ChatGPT（Codex）、Claude Code、Gemini（企业 Google Cloud OAuth）。
 *
 * 独立于 api/client.ts（避免高冲突文件改动）：复用 base/auth 与 ApiError，
 * 自己发同源 /api 请求，带上账号云 access token（并保留一次续期重放）。
 * 本文件不接触任何第三方 token：后端只回状态 / 邮箱 / 项目，令牌永远留在后端。
 */
import { getAccessToken, getAuth, refreshAuth } from "./auth";
import { API_BASE } from "./base";
import { ApiError } from "./client";

export interface CodexAccountStatus {
  logged_in: boolean;
  auth_mode: string | null;
  email: string | null;
  plan: string | null;
  account_id: string | null;
  expires_at: string | null;
  binary_found: boolean;
  pending_login: CodexLoginSession | null;
}

export interface CodexLoginSession {
  login_id: string;
  status: string;
  url: string;
  code: string;
  message: string;
  expires_in: number;
}

export interface ClaudeAccountStatus {
  logged_in: boolean;
  auth_mode: string | null;
  binary_found: boolean;
  created_at: string | null;
  pending_login: ClaudeLoginSession | null;
}

export interface ClaudeLoginSession {
  login_id: string;
  status: string;
  url: string;
  message: string;
  needs_code: boolean;
  expires_in: number;
}

export interface GeminiPersonalPath {
  mode: string;
  title: string;
  message: string;
  docs_url: string;
  api_key_docs_url: string;
  antigravity_faq_url: string;
  key_provider: string;
  antigravity_login_supported: boolean;
}

export interface GeminiQuota {
  official_quota_wired: boolean;
  official_quota_error: string | null;
  local_usage: unknown;
  message: string;
}

export interface GeminiLoginSession {
  login_id: string;
  status: string;
  message: string;
  email: string;
  auth_mode: string;
  authorize_url: string;
  redirect_uri: string;
  expires_in: number;
  logged_in: boolean;
  needs_project: boolean;
  project_id: string | null;
}

export interface GeminiAccountStatus {
  logged_in: boolean;
  authorized: boolean;
  auth_mode: string;
  email: string | null;
  name: string | null;
  project_id: string | null;
  location: string | null;
  status: string;
  message: string;
  personal_path: GeminiPersonalPath | null;
  has_api_key: boolean;
  oauth_ready: boolean;
  oauth_redirect_uri: string;
  default_location: string;
  pending_login: GeminiLoginSession | null;
  quota: GeminiQuota | null;
  cloud_managed: boolean;
  cloud_ready: boolean;
  cloud_error: string | null;
  error: string | null;
  updated_at: string | null;
}

export interface GeminiLogoutResult {
  removed: boolean;
  status: GeminiAccountStatus;
}

async function send(method: string, path: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (
    typeof window !== "undefined" &&
    (window as Window & { fluxDesktop?: { isDesktop?: boolean } }).fluxDesktop?.isDesktop
  ) {
    headers["X-Flux-Desktop"] = "1";
  }
  const token = getAccessToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  try {
    return await fetch(`${API_BASE}${path}`, {
      method,
      headers: Object.keys(headers).length > 0 ? headers : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("无法连接后端服务，请确认 Flux 后端已启动", "network_error", 0);
  }
}

interface Envelope<T> {
  success: boolean;
  code: string;
  message: string;
  data: T | null;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response = await send(method, path, body);
  if (response.status === 401 && getAuth()) {
    const renewed = await refreshAuth();
    if (renewed) response = await send(method, path, body);
  }
  let envelope: Envelope<T> | null = null;
  try {
    envelope = (await response.json()) as Envelope<T>;
  } catch {
    throw new ApiError(`后端返回了无法解析的响应（HTTP ${response.status}）`, "bad_response", response.status);
  }
  if (!response.ok || envelope.success === false || envelope.data === null) {
    throw new ApiError(
      envelope.message || `请求失败（HTTP ${response.status}）`,
      envelope.code || "unknown_error",
      response.status,
    );
  }
  return envelope.data;
}

export const subscriptionsApi = {
  codexStatus: () => request<CodexAccountStatus>("GET", "/codex-account"),
  startCodexLogin: () => request<CodexLoginSession>("POST", "/codex-account/login", {}),
  codexLoginState: (loginId: string) =>
    request<CodexLoginSession>("GET", `/codex-account/login/${encodeURIComponent(loginId)}`),
  logoutCodex: () => request<{ removed: boolean }>("POST", "/codex-account/logout", {}),

  claudeStatus: () => request<ClaudeAccountStatus>("GET", "/claude-account"),
  startClaudeLogin: () => request<ClaudeLoginSession>("POST", "/claude-account/login", {}),
  claudeLoginState: (loginId: string) =>
    request<ClaudeLoginSession>("GET", `/claude-account/login/${encodeURIComponent(loginId)}`),
  submitClaudeCode: (loginId: string, code: string) =>
    request<ClaudeLoginSession>(
      "POST",
      `/claude-account/login/${encodeURIComponent(loginId)}/code`,
      { code },
    ),
  logoutClaude: () => request<{ removed: boolean }>("POST", "/claude-account/logout", {}),

  geminiStatus: () => request<GeminiAccountStatus>("GET", "/gemini"),
  startGeminiLogin: () => request<GeminiLoginSession>("POST", "/gemini/login", {}),
  geminiLoginState: (loginId: string) =>
    request<GeminiLoginSession>("GET", `/gemini/login/${encodeURIComponent(loginId)}`),
  saveGeminiProject: (projectId: string, location: string) =>
    request<GeminiAccountStatus>("POST", "/gemini/project", {
      project_id: projectId.trim(),
      location: location.trim(),
    }),
  logoutGemini: () => request<GeminiLogoutResult>("POST", "/gemini/logout", {}),
};
