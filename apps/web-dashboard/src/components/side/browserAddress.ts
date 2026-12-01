/**
 * 内置浏览器地址解析（纯函数，前端与 Electron 主进程共用同一套口径）。
 *
 * - 只允许 http / https；
 * - `file:` / `javascript:` / `data:` / `about:` 等危险协议直接中文拒绝；
 * - 非 URL 文本按搜索处理（Bing）；
 * - 不允许把内置浏览器当成跳板去打开 Flux 后端 / 工作台自身 origin。
 */

export const BROWSER_HOME = "https://www.bing.com";

export interface BrowserAddress {
  kind: "url" | "search" | "error";
  /** kind=url/search 时的目标地址 */
  url?: string;
  /** kind=error 时的中文原因 */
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

const LOOPBACK_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "[::1]"]);

function searchUrl(text: string): string {
  return `https://www.bing.com/search?q=${encodeURIComponent(text)}`;
}

function looksLikeHost(value: string): boolean {
  if (/\s/.test(value)) return false;
  const host = value.split(/[/?#]/, 1)[0] ?? "";
  if (!host) return false;
  if (/^localhost(:\d+)?$/i.test(host)) return true;
  if (/^127(?:\.\d+){3}(?::\d+)?$/.test(host)) return true;
  if (/^\[[0-9a-f:]+\](?::\d+)?$/i.test(host)) return true;
  if (host.includes(":")) {
    return /^[a-z0-9.-]+(\.[a-z0-9-]+)+:\d+$/i.test(host);
  }
  return /^[a-z0-9.-]+(\.[a-z0-9-]+)+$/i.test(host);
}

function normalizeHostInput(value: string): string {
  const host = value.split(/[/?#]/, 1)[0] ?? "";
  const loopback = LOOPBACK_HOSTS.has(host.split(":")[0] ?? "") || host.startsWith("127.0.0.1");
  return `${loopback ? "http" : "https"}://${value}`;
}

function originOf(url: string): string | null {
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

function isLoopbackHost(hostname: string): boolean {
  return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "::1" || hostname === "[::1]";
}

function effectivePort(url: URL): string {
  return url.port || (url.protocol === "https:" ? "443" : "80");
}

function isBlockedOrigin(url: URL, blockedOrigins: readonly string[]): boolean {
  if (blockedOrigins.includes(url.origin)) return true;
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
 * 解析地址栏输入。`blockedOrigins` 用于禁止打开工作台 / 后端自身（避免页面直接访问本机 API）。
 */
export function resolveBrowserAddress(
  input: string,
  blockedOrigins: readonly string[] = [],
): BrowserAddress {
  const value = (input ?? "").trim();
  if (!value) return { kind: "url", url: BROWSER_HOME };
  // 先识别 host[:port][/path]：`localhost:8000/x` 是主机而不是 `localhost:` 协议。
  if (!value.includes("://") && looksLikeHost(value)) {
    return resolveBrowserAddress(normalizeHostInput(value), blockedOrigins);
  }
  if (value.includes("://") || /^[a-z][a-z0-9+.-]*:/i.test(value)) {
    const scheme = (value.split(":", 1)[0] ?? "").toLowerCase();
    if (DANGEROUS_SCHEMES.has(scheme)) {
      return { kind: "error", message: "内置浏览器只允许打开 http / https 地址。" };
    }
    if (scheme !== "http" && scheme !== "https") {
      return { kind: "error", message: "内置浏览器只允许打开 http / https 地址。" };
    }
    let parsed: URL;
    try {
      parsed = new URL(value);
    } catch {
      return { kind: "error", message: "地址格式不正确，请检查后再试。" };
    }
    if (!parsed.hostname) {
      return { kind: "error", message: "地址缺少主机名。" };
    }
    if (isBlockedOrigin(parsed, blockedOrigins)) {
      return {
        kind: "error",
        message: "不能在内置浏览器里打开 Flux 工作台或后端自身，避免页面直接访问本机接口。",
      };
    }
    return { kind: "url", url: parsed.toString() };
  }
  if (looksLikeHost(value)) {
    const candidate = normalizeHostInput(value);
    return resolveBrowserAddress(candidate, blockedOrigins);
  }
  return { kind: "search", url: searchUrl(value) };
}

/** 当前工作台 origin（Web 端 / 后端代理都走它）；桌面端由主进程再补后端 origin。 */
export function currentWorkbenchOrigin(): string {
  try {
    return window.location.origin;
  } catch {
    return "";
  }
}

/** 地址栏展示用：去掉尾部斜杠，搜索 URL 保持原样。 */
export function displayAddress(url: string | undefined): string {
  if (!url) return "";
  if (url === BROWSER_HOME) return "";
  return url;
}

export { originOf };
