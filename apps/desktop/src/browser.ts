/**
 * 内置浏览器 / Agent 浏览器的纯逻辑：URL 策略与 WebContentsView 边界换算。
 * 不启动 GUI，node:test 可以直接覆盖（dist 编译产物）。
 */

export const BROWSER_HOME = "https://www.bing.com";

export interface ViewRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface UrlResult {
  ok: boolean;
  url?: string;
  message?: string;
}

const DANGEROUS_SCHEMES = new Set([
  "file",
  "javascript",
  "data",
  "about",
  "chrome",
  "chrome-extension",
  "vbscript",
  "blob",
  "ftp",
]);

const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);

function looksLikeHost(value: string): boolean {
  if (/\s/.test(value)) return false;
  const host = value.split(/[/?#]/, 1)[0] ?? "";
  if (!host) return false;
  if (/^localhost(:\d+)?$/i.test(host)) return true;
  if (/^127(?:\.\d+){3}(?::\d+)?$/.test(host)) return true;
  if (/^\[[0-9a-f:]+\](?::\d+)?$/i.test(host)) return true;
  if (host.includes(":")) return /^[a-z0-9.-]+(\.[a-z0-9-]+)+:\d+$/i.test(host);
  return /^[a-z0-9.-]+(\.[a-z0-9-]+)+$/i.test(host);
}

function searchUrl(text: string): string {
  return `https://www.bing.com/search?q=${encodeURIComponent(text)}`;
}

function isLoopbackHost(hostname: string): boolean {
  return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "::1" || hostname === "[::1]";
}

function effectivePort(url: URL): string {
  return url.port || (url.protocol === "https:" ? "443" : "80");
}

function originBlocked(url: URL, blockedOrigins: readonly string[]): boolean {
  if (blockedOrigins.includes(url.origin)) return true;
  // 后端 / 工作台只监听回环；localhost 与 127.0.0.1 指向同一服务，按端口一并拦截。
  if (!isLoopbackHost(url.hostname)) return false;
  return blockedOrigins.some((origin) => {
    try {
      const blocked = new URL(origin);
      return isLoopbackHost(blocked.hostname) && effectivePort(blocked) === effectivePort(url);
    } catch {
      return false;
    }
  });
}

/**
 * 用户地址栏解析：允许 http/https、localhost 预览与非 URL 搜索；
 * 拒绝 file/javascript/data 等危险协议，也拒绝打开工作台 / 后端自身。
 */
export function resolveBrowserUrl(
  input: string,
  blockedOrigins: readonly string[] = [],
): UrlResult {
  const value = (input ?? "").trim();
  if (!value) return { ok: true, url: BROWSER_HOME };
  if (!value.includes("://") && looksLikeHost(value)) {
    const host = value.split(/[/?#]/, 1)[0] ?? "";
    const loopback = LOOPBACK.has(host.split(":")[0] ?? "") || host.startsWith("127.");
    return resolveBrowserUrl(`${loopback ? "http" : "https"}://${value}`, blockedOrigins);
  }
  if (value.includes("://") || /^[a-z][a-z0-9+.-]*:/i.test(value)) {
    const scheme = (value.split(":", 1)[0] ?? "").toLowerCase();
    if (!["http", "https"].includes(scheme) || DANGEROUS_SCHEMES.has(scheme)) {
      return { ok: false, message: "内置浏览器只允许打开 http / https 地址。" };
    }
    let parsed: URL;
    try {
      parsed = new URL(value);
    } catch {
      return { ok: false, message: "地址格式不正确，请检查后再试。" };
    }
    if (!parsed.hostname) return { ok: false, message: "地址缺少主机名。" };
    if (originBlocked(parsed, blockedOrigins)) {
      return {
        ok: false,
        message:
          "不能在内置浏览器里打开 Flux 工作台或后端自身，避免页面直接访问本机接口。",
      };
    }
    return { ok: true, url: parsed.toString() };
  }
  return { ok: true, url: searchUrl(value) };
}

/** Agent 命令只接受 http/https（不接受搜索 / 非 URL 文本）。 */
export function resolveHttpUrl(input: string, blockedOrigins: readonly string[] = []): UrlResult {
  const value = (input ?? "").trim();
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    return { ok: false, message: "Agent 浏览器只允许打开完整的 http / https 地址。" };
  }
  if (!["http:", "https:"].includes(parsed.protocol)) {
    return { ok: false, message: "Agent 浏览器只允许打开 http / https 地址。" };
  }
  if (!parsed.hostname) return { ok: false, message: "地址缺少主机名。" };
  if (originBlocked(parsed, blockedOrigins)) {
    return {
      ok: false,
      message: "不能把 Agent 浏览器指向 Flux 工作台或后端自身。",
    };
  }
  return { ok: true, url: parsed.toString() };
}

/**
 * 把渲染进程的 getBoundingClientRect（CSS px）换算成 WebContentsView 的 DIP 边界。
 * 幂等：窗口缩放 / DPI / 侧栏拖动后重复调用即可。
 */
export function viewBounds(
  rect: ViewRect | null,
  zoom: number,
  contentWidth: number,
  contentHeight: number,
): ViewRect | null {
  if (!rect) return null;
  if (![rect.x, rect.y, rect.width, rect.height].every((value) => Number.isFinite(value))) {
    return null;
  }
  const factor = Number.isFinite(zoom) && zoom > 0 ? zoom : 1;
  if (![contentWidth, contentHeight].every((value) => Number.isFinite(value) && value > 0)) {
    return null;
  }
  const x = Math.min(Math.max(0, Math.round(rect.x * factor)), contentWidth - 1);
  const y = Math.min(Math.max(0, Math.round(rect.y * factor)), contentHeight - 1);
  const width = Math.min(Math.max(0, Math.round(rect.width * factor)), contentWidth - x);
  const height = Math.min(Math.max(0, Math.round(rect.height * factor)), contentHeight - y);
  if (width <= 0 || height <= 0) return null;
  return { x, y, width, height };
}

export function emptyBrowserState(): {
  url: string;
  title: string;
  can_go_back: boolean;
  can_go_forward: boolean;
  loading: boolean;
} {
  return { url: "", title: "", can_go_back: false, can_go_forward: false, loading: false };
}
