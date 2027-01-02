/** Shared Web/desktop client for the existing Flux Cloud authority. */
import { API_BASE, CLOUD_BASE_URL } from "./base";

const STORAGE_KEY = "flux.cloud.session";
const EXPIRY_SKEW_MS = 30_000;
const DEFAULT_EXPIRES_IN = 1800;
const REQUEST_TIMEOUT_MS = 35_000;

export interface CloudAuth {
  accessToken: string;
  refreshToken: string;
  /** Absolute epoch milliseconds, never recomputed when reading storage. */
  expiresAt: number;
  user: { id: string; username: string } | null;
}
export type AuthBootstrap = "authenticated" | "login-required" | "no-cloud";

const str = (value: unknown): string => typeof value === "string" ? value : "";
function userFrom(value: unknown): CloudAuth["user"] {
  if (!value || typeof value !== "object") return null;
  const user = value as Record<string, unknown>;
  return { id: typeof user.id === "number" ? String(user.id) : str(user.id), username: str(user.username) };
}
function toAuth(data: unknown): CloudAuth | null {
  if (!data || typeof data !== "object") return null;
  const record = data as Record<string, unknown>;
  const accessToken = str(record.access_token), refreshToken = str(record.refresh_token);
  if (!accessToken || !refreshToken) return null;
  const ttl = typeof record.expires_in === "number" && Number.isFinite(record.expires_in) ? Math.max(0, record.expires_in) : DEFAULT_EXPIRES_IN;
  return { accessToken, refreshToken, expiresAt: Date.now() + ttl * 1000, user: userFrom(record.user) };
}
function storedAuth(data: unknown): CloudAuth | null {
  if (!data || typeof data !== "object") return null;
  const record = data as Record<string, unknown>;
  if (!str(record.accessToken) || !str(record.refreshToken) || typeof record.expiresAt !== "number" || !Number.isFinite(record.expiresAt)) return null;
  return { accessToken: str(record.accessToken), refreshToken: str(record.refreshToken), expiresAt: record.expiresAt, user: userFrom(record.user) };
}

let memoryAuth: CloudAuth | null = null;
let bootstrapInFlight: Promise<AuthBootstrap> | null = null;
let refreshInFlight: { token: string; promise: Promise<CloudAuth | null> } | null = null;

/** A token rotation may keep the owner. Without a stable ID, require the same session. */
export function sameAccount(first: CloudAuth | null, second: CloudAuth | null): boolean {
  if (!first || !second) return first === second;
  if (first.user?.id || second.user?.id) return first.user?.id === second.user?.id;
  return first.refreshToken === second.refreshToken;
}

export function getAuth(): CloudAuth | null {
  if (typeof window === "undefined") return null;
  let stored: string | null;
  try {
    stored = window.localStorage.getItem(STORAGE_KEY);
  } catch { return memoryAuth; }
  try {
    memoryAuth = stored ? storedAuth(JSON.parse(stored) as unknown) : null;
    return memoryAuth;
  } catch { memoryAuth = null; return null; }
}
export function setAuth(auth: CloudAuth): void {
  memoryAuth = auth;
  try { window.localStorage.setItem(STORAGE_KEY, JSON.stringify(auth)); }
  catch { /* Private storage: keep the current session in memory. */ }
  notifyAuthChanged();
}
export function clearAuth(): void {
  memoryAuth = null;
  bootstrapInFlight = null;
  try { window.localStorage.removeItem(STORAGE_KEY); }
  catch { /* In-memory session is still cleared. */ }
  notifyAuthChanged();
}
export function getAccessToken(): string | null { return getAuth()?.accessToken ?? null; }
export function isAuthValid(auth: CloudAuth | null): boolean { return auth !== null && Date.now() < auth.expiresAt - EXPIRY_SKEW_MS; }
export function buildLoginUrl(next: string): string {
  return `${CLOUD_BASE_URL}/login${next ? `?next=${encodeURIComponent(next)}` : ""}`;
}

export const FLUX_AUTH_CHANGED = "flux:auth-changed";
function notifyAuthChanged(): void {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(FLUX_AUTH_CHANGED));
}

class CloudRequestError extends Error {
  readonly status: number;
  constructor(message: string, status: number) { super(message); this.status = status; }
}
async function cloudRequest(path: string, body?: unknown): Promise<unknown> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method: body === undefined ? "GET" : "POST", cache: "no-store",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal,
    });
    const envelope = await response.json().catch(() => null) as { success?: boolean; message?: unknown; data?: unknown } | null;
    if (!response.ok || !envelope || envelope.success !== true) {
      throw new CloudRequestError(str(envelope?.message) || `无法读取登录状态或完成登录（HTTP ${response.status}），请重试`, response.status);
    }
    return envelope.data;
  } catch (error) {
    if (error instanceof CloudRequestError) throw error;
    throw new CloudRequestError("暂时无法连接 Flux 登录服务，请检查连接后重试", 0);
  } finally { clearTimeout(timer); }
}
async function requestAuth(path: string, body: unknown): Promise<CloudAuth> {
  const auth = toAuth(await cloudRequest(path, body));
  if (!auth) throw new CloudRequestError("账号云返回的令牌无法解析，请重新登录", 502);
  return auth;
}
async function postCloud(path: string, body: unknown): Promise<CloudAuth> {
  const auth = await requestAuth(path, body);
  setAuth(auth);
  return auth;
}
export async function logoutAuth(): Promise<void> {
  let failure: unknown = null;
  try { await cloudRequest("/cloud/logout", {}); }
  catch (error) { failure = error; }
  finally { clearAuth(); }
  if (failure) throw failure;
}
export async function loginWithPassword(identifier: string, password: string): Promise<CloudAuth> {
  const auth = await postCloud("/cloud/login", { identifier: identifier.trim(), password });
  bootstrapInFlight = Promise.resolve("authenticated");
  return auth;
}
/** A delayed 401 must never refresh another account or restore a signed-out session. */
export function refreshAuth(expected: CloudAuth | null = getAuth()): Promise<CloudAuth | null> {
  const current = getAuth();
  if (!expected || !current || !sameAccount(expected, current)) return Promise.resolve(null);
  // A concurrent request may already have rotated these credentials.
  if (current.refreshToken !== expected.refreshToken) {
    return Promise.resolve(isAuthValid(current) ? current : null);
  }
  const token = current.refreshToken;
  if (refreshInFlight?.token === token) return refreshInFlight.promise;
  const stillCurrent = () => {
    const active = getAuth();
    return active?.refreshToken === token && sameAccount(current, active);
  };
  const promise = (async () => {
    try {
      const renewed = await requestAuth("/cloud/refresh", { refresh_token: token });
      if (!stillCurrent() || (current.user?.id && !sameAccount(current, renewed))) return null;
      setAuth(renewed);
      return renewed;
    } catch (error) {
      if (!stillCurrent()) return null;
      if (error instanceof CloudRequestError && [401, 403].includes(error.status)) { clearAuth(); return null; }
      throw error;
    } finally {
      if (refreshInFlight?.token === token) refreshInFlight = null;
    }
  })();
  refreshInFlight = { token, promise };
  return promise;
}

async function runBootstrap(): Promise<AuthBootstrap> {
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  if (code) {
    try { await postCloud("/cloud/exchange", { code }); }
    catch (error) { clearAuth(); throw error; }
    finally {
      // Single-use codes must not survive a refresh, including failed exchanges.
      url.searchParams.delete("code");
      window.history.replaceState(null, "", url.toString());
    }
  }
  if (isAuthValid(getAuth())) return "authenticated";
  const desktop = window.fluxDesktop?.isDesktop;
  if (!desktop && getAuth() && await refreshAuth()) return "authenticated";
  const session = await cloudRequest("/cloud/session") as { configured?: unknown; authenticated?: unknown } | null;
  if (!session || typeof session.configured !== "boolean") throw new Error("无法读取登录状态，请重新连接");
  if (!session.configured) return "no-cloud";
  const desktopUser = (session as { user?: unknown }).user;
  const desktopTokens = session as { access_token?: unknown; refresh_token?: unknown; expires_in?: unknown };
  if (desktop && session.authenticated === true && typeof desktopTokens.access_token === "string" && typeof desktopTokens.refresh_token === "string") {
    const restored = toAuth({
      access_token: desktopTokens.access_token,
      refresh_token: desktopTokens.refresh_token,
      expires_in: desktopTokens.expires_in,
      user: desktopUser,
    });
    if (restored && !isAuthValid(getAuth())) setAuth(restored);
    if (restored && (!getAuth()?.user || !getAuth()?.user?.username)) setAuth(restored);
  }
  // Desktop's loopback backend owns and renews the durable cloud session.
  if (desktop && session.authenticated === true) return "authenticated";
  return "login-required";
}
/** StrictMode shares a single code exchange. Only explicit retry resets it. */
export function bootstrapAuth(retry = false): Promise<AuthBootstrap> {
  if (retry) bootstrapInFlight = null;
  if (!bootstrapInFlight) bootstrapInFlight = runBootstrap();
  return bootstrapInFlight;
}
