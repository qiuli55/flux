import { API_BASE, CLOUD_BASE_URL } from "./base";
import { getAuth, refreshAuth, sameAccount } from "./auth";
import { api } from "./client";

export type BuiltinModelState = "pending" | "retrying" | "ready" | "zero_balance" | "rate_limited" | "blocked" | "disabled" | "unavailable" | "failed";
export type BuiltinModelAction = "refresh" | "top_up";
export type BuiltinModelActionWire = BuiltinModelAction | "recharge" | "usage_records";

export interface BuiltinModelStatus {
  state: BuiltinModelState;
  reason: string;
  balance_minor: number | null;
  currency: string;
  observed_at: string | null;
  models: { id: string; display_name: string }[];
  available_actions: BuiltinModelAction[];
  action_links: Partial<Record<BuiltinModelAction, string>>;
}

export interface BuiltinOffer {
  model: string;
  displayName: string;
  offerId: string;
  priceVersion: string;
}

export interface PaidMessageAuthorization {
  clientMessageId: string;
  grantId: string;
}

export interface BuiltinDevice {
  id: string;
  name: string;
}

export class BuiltinModelsError extends Error {
  readonly status: number;
  constructor(message: string, status = 0) {
    super(message);
    this.name = "BuiltinModelsError";
    this.status = status;
  }
}

const STATES = new Set<BuiltinModelState>(["pending", "retrying", "ready", "zero_balance", "rate_limited", "blocked", "disabled", "unavailable", "failed"]);
const ACTIONS = new Set<BuiltinModelAction>(["refresh", "top_up"]);

export function normalizeBuiltinModelAction(value: unknown): BuiltinModelAction | null {
  if (typeof value !== "string") return null;
  switch (value.trim()) {
    case "refresh": case "usage_records": return "refresh";
    case "top_up": case "recharge": return "top_up";
    default: return null;
  }
}

function object(value: unknown, message: string): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new BuiltinModelsError(message, 502);
  return value as Record<string, unknown>;
}

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value !== "string") throw new BuiltinModelsError("内置模型状态格式不正确", 502);
  return value.trim();
}

export function builtinModelActionUrl(status: BuiltinModelStatus, action: BuiltinModelActionWire): string | null {
  const canonicalAction = normalizeBuiltinModelAction(action);
  if (!canonicalAction || !status.available_actions.includes(canonicalAction)) return null;
  const raw = status.action_links[canonicalAction];
  if (!raw) return null;
  try {
    const url = new URL(raw);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return null;
    return url.href;
  } catch {
    return null;
  }
}

export function parseBuiltinModelStatus(value: unknown): BuiltinModelStatus {
  const raw = object(value, "内置模型状态格式不正确");
  const state = text(raw.state) as BuiltinModelState;
  if (!STATES.has(state)) throw new BuiltinModelsError("内置模型开通状态无法识别", 502);
  const balance = raw.balance_minor;
  if (balance !== null && balance !== undefined &&
    (typeof balance !== "number" || !Number.isSafeInteger(balance) || balance < 0)) {
    throw new BuiltinModelsError("内置模型余额格式不正确", 502);
  }
  const balanceMinor = typeof balance === "number" ? balance : null;
  const currency = text(raw.currency).toUpperCase();
  if (balanceMinor !== null && !/^[A-Z]{3}$/.test(currency)) throw new BuiltinModelsError("内置模型余额缺少有效币种", 502);
  const observedAt = raw.observed_at === null || raw.observed_at === undefined ? null : text(raw.observed_at);
  if (observedAt && !Number.isFinite(Date.parse(observedAt))) throw new BuiltinModelsError("内置模型数据时间格式不正确", 502);
  if (!Array.isArray(raw.models)) throw new BuiltinModelsError("内置模型目录格式不正确", 502);
  const modelIds = new Set<string>();
  const models = raw.models.map((item) => {
    const model = object(item, "内置模型目录格式不正确");
    const id = text(model.id);
    const displayName = text(model.display_name);
    if (!id || !displayName || modelIds.has(id)) throw new BuiltinModelsError("内置模型目录格式不正确", 502);
    modelIds.add(id);
    return { id, display_name: displayName };
  });
  if (!Array.isArray(raw.available_actions)) throw new BuiltinModelsError("内置模型操作格式不正确", 502);
  const availableActions = [...new Set(raw.available_actions.map(normalizeBuiltinModelAction).filter(
    (action): action is BuiltinModelAction => action !== null && ACTIONS.has(action),
  ))];
  const rawLinks = raw.action_links === undefined || raw.action_links === null ? {} : object(raw.action_links, "内置模型操作链接格式不正确");
  const actionLinks: BuiltinModelStatus["action_links"] = {};
  const entries = Object.entries(rawLinks).sort(([left], [right]) =>
    Number(right === "refresh" || right === "top_up") - Number(left === "refresh" || left === "top_up"));
  for (const [rawAction, link] of entries) {
    const action = normalizeBuiltinModelAction(rawAction);
    if (!action || !availableActions.includes(action) || actionLinks[action]) continue;
    if (link !== undefined && link !== null && typeof link !== "string") throw new BuiltinModelsError("内置模型操作链接格式不正确", 502);
    if (typeof link === "string" && link.trim()) actionLinks[action] = link.trim();
  }
  return {
    state,
    reason: text(raw.reason),
    balance_minor: balanceMinor,
    currency,
    observed_at: observedAt || null,
    models,
    available_actions: availableActions,
    action_links: actionLinks,
  };
}

async function requestStatus(token: string, signal: AbortSignal): Promise<Response> {
  try {
    return await fetch(window.fluxDesktop?.isDesktop
      ? `${API_BASE}/cloud/builtin-models/status`
      : `${CLOUD_BASE_URL}/api/me/builtin-models/status`, {
      cache: "no-store",
      headers: { Accept: "application/json", ...(window.fluxDesktop?.isDesktop ? {} : { Authorization: `Bearer ${token}` }) },
      redirect: "error",
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new BuiltinModelsError("无法连接 Flux 账号云，请检查网络后重试");
  }
}

/** The account cloud owns this resource. It is not a local-node model endpoint. */
export async function fetchBuiltinModelStatus(): Promise<BuiltinModelStatus> {
  const auth = getAuth();
  if (!auth) throw new BuiltinModelsError("登录 Flux 后才能使用内置模型", 401);
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 20_000);
  try {
    let response = await requestStatus(auth.accessToken, controller.signal);
    if (response.status === 401) {
      const refreshed = await refreshAuth(auth);
      if (!refreshed || getAuth()?.refreshToken !== refreshed.refreshToken) throw new BuiltinModelsError("登录已过期，请重新登录", 401);
      response = await requestStatus(refreshed.accessToken, controller.signal);
    }
    if (response.status === 401 || response.status === 403) throw new BuiltinModelsError("登录已过期，请重新登录", 401);
    if (response.status === 404 || response.status === 405 || response.status === 501) throw new BuiltinModelsError("当前账号云暂未提供内置模型服务", response.status);
    if (!response.ok) throw new BuiltinModelsError("内置模型状态暂时不可用，请稍后重试", response.status);
    const body = await response.json().catch(() => null) as { data?: unknown } | null;
    if (!sameAccount(auth, getAuth())) throw new BuiltinModelsError("账号已切换，请重新查询", 401);
    return parseBuiltinModelStatus(body && typeof body === "object" && "data" in body ? body.data : body);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw new BuiltinModelsError("查询内置模型状态超时，请稍后重试");
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

async function cloudRequest(path: string, init: RequestInit = {}): Promise<unknown> {
  const auth = getAuth();
  if (!auth) throw new BuiltinModelsError("登录 Flux 后才能使用内置模型", 401);
  const send = (token: string) => fetch(window.fluxDesktop?.isDesktop && (path === "/api/me/builtin-models/status" || path === "/api/me/newapi/permit")
    ? `${API_BASE}/cloud${path === "/api/me/builtin-models/status" ? "/builtin-models/status" : "/newapi/permit"}`
    : `${CLOUD_BASE_URL}${path}`, {
    ...init,
    headers: { Accept: "application/json", ...(window.fluxDesktop?.isDesktop ? {} : { Authorization: `Bearer ${token}` }), ...(init.body ? { "Content-Type": "application/json" } : {}), ...init.headers },
    redirect: "error",
    signal: init.signal ?? AbortSignal.timeout(20_000),
  }).catch(() => { throw new BuiltinModelsError("无法连接 Flux 账号云，请检查网络后重试"); });
  let response = await send(auth.accessToken);
  if (response.status === 401) {
    const refreshed = await refreshAuth(auth);
    if (!refreshed || getAuth()?.refreshToken !== refreshed.refreshToken) throw new BuiltinModelsError("登录已过期，请重新登录", 401);
    response = await send(refreshed.accessToken);
  }
  if (response.status === 401 || response.status === 403) throw new BuiltinModelsError("登录已过期，请重新登录", 401);
  if (response.status === 404 || response.status === 405 || response.status === 501) throw new BuiltinModelsError("当前账号云暂未提供内置模型服务", response.status);
  if (!response.ok) throw new BuiltinModelsError("内置模型请求未完成，请检查余额、设备和模型权限", response.status);
  const result = await response.json().catch(() => { throw new BuiltinModelsError("账号云返回了无法解析的响应", 502); });
  if (!sameAccount(auth, getAuth())) throw new BuiltinModelsError("账号已切换，请重试", 401);
  return result;
}

export async function fetchBuiltinOffers(runtime: string): Promise<BuiltinOffer[]> {
  if (!/^[a-z0-9_-]+$/.test(runtime)) return [];
  const capabilities = object(await api.getCommerceCapabilities(), "内置模型能力格式不正确");
  if (!Array.isArray(capabilities.supported_sources) || !capabilities.supported_sources.includes("flux") || capabilities.device_binding_state !== "bound") return [];
  const body = object(await api.getCommerceCatalog(runtime), "内置模型目录格式不正确");
  if (body.mock !== false || body.personal !== true || !Array.isArray(body.items)) return [];
  return body.items.map((item) => {
    const offer = object(item, "内置模型目录格式不正确");
    const model = text(offer.model_id);
    const offerId = text(offer.offer_id);
    const priceVersion = text(offer.price_version);
    if (!model || !offerId.startsWith("na_") || !priceVersion) throw new BuiltinModelsError("内置模型报价不完整", 502);
    return { model, displayName: text(offer.display_name) || model, offerId, priceVersion };
  });
}

export async function resolveBuiltinDevice(): Promise<{ selected: string; devices: BuiltinDevice[] }> {
  if (window.fluxDesktop?.getBuiltinDevice) {
    const result = await window.fluxDesktop.getBuiltinDevice();
    if (!result.deviceId) throw new BuiltinModelsError("当前设备尚未绑定 Flux 账号");
    return { selected: result.deviceId, devices: [{ id: result.deviceId, name: "当前桌面设备" }] };
  }
  const listed = await cloudRequest("/api/devices");
  if (!Array.isArray(listed)) throw new BuiltinModelsError("设备列表格式不正确", 502);
  const devices = listed.map((item) => {
    const device = object(item, "设备列表格式不正确");
    const id = text(device.device_id);
    if (!id) throw new BuiltinModelsError("设备列表格式不正确", 502);
    return { id, name: text(device.name) || id };
  });
  const owner = getAuth()?.user?.id ?? "default";
  const saved = window.localStorage.getItem(`flux.builtin.device.${owner}`) ?? "";
  const selected = devices.some((device) => device.id === saved) ? saved : devices.length === 1 ? devices[0]?.id ?? "" : "";
  return { selected, devices };
}

export function rememberBuiltinDevice(deviceId: string): void {
  const owner = getAuth()?.user?.id ?? "default";
  window.localStorage.setItem(`flux.builtin.device.${owner}`, deviceId);
}

export async function authorizeBuiltinMessage(offer: BuiltinOffer, deviceId: string): Promise<PaidMessageAuthorization> {
  if (!deviceId.trim()) throw new BuiltinModelsError("当前设备尚未绑定 Flux 账号，请先完成设备连接");
  const clientMessageId = window.crypto.randomUUID();
  const body = object(await cloudRequest("/api/me/newapi/permit", {
    method: "POST",
    body: JSON.stringify({ device_id: deviceId, model: offer.model, client_message_id: clientMessageId, price_version: offer.priceVersion }),
  }), "内置模型授权格式不正确");
  const grantId = text(body.grant_id);
  if (!grantId.startsWith("na_")) throw new BuiltinModelsError("内置模型授权格式不正确", 502);
  return { clientMessageId, grantId };
}

export function builtinModelStateLabel(status: BuiltinModelStatus): string {
  if ((status.state === "ready" || status.state === "zero_balance") && status.balance_minor === 0) return "余额不足";
  const labels: Record<BuiltinModelState, string> = {
    pending: "开通中", retrying: "开通重试中", ready: "已开通", zero_balance: "余额不足", rate_limited: "请求受限", blocked: "暂不可用",
    disabled: "已停用", unavailable: "暂不可用", failed: "开通失败",
  };
  return labels[status.state];
}

export function builtinModelStateMessage(status: BuiltinModelStatus): string {
  if (status.reason) return status.reason;
  if ((status.state === "ready" || status.state === "zero_balance") && status.balance_minor === 0) return "当前账号余额不足，充值到账后可继续使用。";
  const messages: Record<BuiltinModelState, string> = {
    pending: "正在为当前账号开通内置模型。", retrying: "开通暂时未完成，服务端会自动重试。",
    ready: "当前账号的内置模型已开通。", zero_balance: "当前账号余额不足，请先充值。", rate_limited: "当前账号请求受限，请稍后重试。", blocked: "当前账号的内置模型暂不可用。",
    disabled: "当前账号的内置模型已停用。", unavailable: "内置模型暂时不可用。",
    failed: "内置模型开通失败，请稍后重试。",
  };
  return messages[status.state];
}

export function formatBuiltinBalance(status: BuiltinModelStatus): string {
  if (status.balance_minor === null) return "暂不可用";
  const amount = status.balance_minor / 100;
  try {
    return new Intl.NumberFormat("zh-CN", { style: "currency", currency: status.currency, minimumFractionDigits: 2 }).format(amount);
  } catch {
    return `${amount.toFixed(2)} ${status.currency}`;
  }
}

