import { randomBytes, timingSafeEqual } from "node:crypto";
import { createReadStream } from "node:fs";
import { readFile, stat } from "node:fs/promises";
import { createServer, request as httpRequest, type IncomingMessage, type ServerResponse } from "node:http";
import { createServer as createNetServer, type Socket } from "node:net";
import { extname, join, resolve, sep } from "node:path";

const COOKIE = "flux_desktop_session";
const MIME: Record<string, string> = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
  ".png": "image/png", ".jpg": "image/jpeg", ".ico": "image/x-icon", ".woff2": "font/woff2",
  ".ttf": "font/ttf", ".wasm": "application/wasm",
};

export async function unusedPort(): Promise<number> {
  const probe = createNetServer();
  await new Promise<void>((accept, reject) => { probe.once("error", reject); probe.listen(0, "127.0.0.1", accept); });
  const address = probe.address();
  if (!address || typeof address === "string") throw new Error("无法分配本地端口");
  const port = address.port;
  await new Promise<void>((accept, reject) => probe.close((error) => error ? reject(error) : accept()));
  return port;
}

export interface WorkbenchServerOptions {
  rendererDir: string;
  resourcesDir: string;
  backendOrigin: string;
  preferredPort?: number;
  onLogin?: (code: string) => void;
}

export class WorkbenchServer {
  private readonly token = randomBytes(32).toString("hex");
  private readonly server = createServer((req, res) => { void this.handle(req, res).catch(() => {
    if (!res.headersSent) res.writeHead(500);
    res.end("本地工作台请求失败");
  }); });
  private readonly sockets = new Set<Socket>();
  private login: { state: string; expires: number } | null = null;
  origin = "";

  constructor(private readonly options: WorkbenchServerOptions) {
    this.server.on("connection", (socket) => { this.sockets.add(socket); socket.once("close", () => this.sockets.delete(socket)); });
    this.server.on("upgrade", (req, socket, head) => this.upgrade(req, socket as Socket, head));
    this.server.requestTimeout = 0; // Agent 请求和 SSE 可持续数分钟。
  }

  get cookie(): { name: string; value: string } { return { name: COOKIE, value: this.token }; }

  private authorized(req: IncomingMessage): boolean {
    if (req.headers.host !== new URL(this.origin).host) return false;
    if (req.headers.origin && req.headers.origin !== this.origin) return false;
    const value = req.headers.cookie?.split(";").map((item) => item.trim()).find((item) => item.startsWith(`${COOKIE}=`))?.slice(COOKIE.length + 1);
    return Boolean(value && /^[a-f0-9]{64}$/.test(value) && timingSafeEqual(Buffer.from(value), Buffer.from(this.token)));
  }

  async start(): Promise<void> {
    const listen = (port: number) => new Promise<void>((accept, reject) => {
      this.server.once("error", reject);
      this.server.listen(port, "127.0.0.1", () => { this.server.removeListener("error", reject); accept(); });
    });
    try { await listen(this.options.preferredPort ?? 0); }
    catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "EADDRINUSE") throw error;
      await listen(0);
    }
    const address = this.server.address();
    if (!address || typeof address === "string") throw new Error("工作台服务启动失败");
    this.origin = `http://127.0.0.1:${address.port}`;
  }

  loginCallback(): string {
    const state = randomBytes(32).toString("hex");
    this.login = { state, expires: Date.now() + 5 * 60_000 };
    return `${this.origin}/_desktop/auth/callback?state=${state}`;
  }

  private async handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    res.setHeader("X-Content-Type-Options", "nosniff");
    res.setHeader("Referrer-Policy", "no-referrer");
    res.setHeader("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; frame-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'");
    const url = new URL(req.url ?? "/", this.origin);
    if (url.origin !== this.origin) { res.writeHead(400); res.end(); return; }
    if (url.pathname === "/_desktop/auth/callback") {
      const code = url.searchParams.get("code");
      if (req.method !== "GET" || req.headers.host !== new URL(this.origin).host || !this.login || Date.now() > this.login.expires || url.searchParams.get("state") !== this.login.state || !code || code.length < 8 || code.length > 256) {
        res.writeHead(400); res.end("登录回跳已失效，请回到 Flux 重新登录。"); return;
      }
      this.login = null;
      this.options.onLogin?.(code);
      res.setHeader("Cache-Control", "no-store");
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      res.end("<!doctype html><meta charset=utf-8><title>Flux</title><p>登录信息已交给 Flux，你可以关闭此页面并返回工作台。</p>");
      return;
    }
    if (!this.authorized(req)) { res.writeHead(403); res.end("此工作台只允许当前 Flux 桌面会话访问。"); return; }
    if (url.pathname.startsWith("/api/")) { this.proxy(req, res); return; }
    if (req.method !== "GET" && req.method !== "HEAD") { res.writeHead(405); res.end(); return; }
    const desktopFiles: Record<string, string> = { "/_desktop/start": "boot.html", "/_desktop/boot.js": "boot.js", "/_desktop/chrome.js": "chrome.js", "/_desktop/chrome.css": "chrome.css" };
    if (Object.hasOwn(desktopFiles, url.pathname)) {
      const file = join(this.options.resourcesDir, desktopFiles[url.pathname]);
      res.writeHead(200, { "Content-Type": MIME[extname(file)], "Cache-Control": "no-store" });
      res.end(req.method === "HEAD" ? undefined : await readFile(file));
      return;
    }
    let path: string;
    try { path = decodeURIComponent(url.pathname); }
    catch { res.writeHead(404); res.end(); return; }
    const root = resolve(this.options.rendererDir);
    let file = resolve(root, `.${path}`);
    if ((file !== root && !file.startsWith(root + sep)) || path.includes("\0") || path.includes("\\")) { res.writeHead(404); res.end(); return; }
    try {
      if (!(await stat(file)).isFile()) file = join(root, "index.html");
    } catch {
      if (extname(path)) { res.writeHead(404); res.end(); return; }
      file = join(root, "index.html");
    }
    try { await stat(file); }
    catch { res.writeHead(503); res.end("尚未构建工作台，请运行 npm --prefix apps/web-dashboard run build。"); return; }
    res.writeHead(200, {
      "Content-Type": MIME[extname(file)] ?? "application/octet-stream",
      "Cache-Control": file.includes(`${sep}assets${sep}`) ? "public, max-age=31536000, immutable" : "no-store",
    });
    if (req.method === "HEAD") res.end();
    else createReadStream(file).on("error", () => res.destroy()).pipe(res);
  }

  private proxy(req: IncomingMessage, res: ServerResponse): void {
    const headers = { ...req.headers };
    delete headers["x-forwarded-for"]; delete headers["x-real-ip"]; delete headers.forwarded;
    // 保留桌面 Host 与 Origin，让 PTY/LSP 的同源校验在后端保持成立。
    const upstream = httpRequest(new URL(req.url!, this.options.backendOrigin), { method: req.method, headers }, (response) => {
      const responseHeaders = { ...response.headers };
      delete responseHeaders["access-control-allow-origin"];
      res.writeHead(response.statusCode ?? 502, responseHeaders);
      response.on("error", () => res.destroy());
      response.pipe(res); // SSE/大文件直接流式转发，不聚合响应体。
    });
    upstream.on("error", () => { if (!res.headersSent) res.writeHead(502, { "Content-Type": "application/json" }); res.end(JSON.stringify({ success: false, code: "backend_unavailable", message: "本地服务暂不可用，请重试连接。" })); });
    res.once("close", () => upstream.destroy());
    req.once("aborted", () => upstream.destroy());
    req.pipe(upstream);
  }

  private upgrade(req: IncomingMessage, socket: Socket, head: Buffer): void {
    if (!this.authorized(req) || !req.url?.startsWith("/api/")) { socket.end("HTTP/1.1 403 Forbidden\r\n\r\n"); return; }
    const headers = { ...req.headers };
    delete headers["x-forwarded-for"]; delete headers["x-real-ip"]; delete headers.forwarded;
    const upstream = httpRequest(new URL(req.url, this.options.backendOrigin), { headers });
    upstream.once("upgrade", (response, peer, peerHead) => {
      this.sockets.add(peer);
      peer.once("close", () => this.sockets.delete(peer));
      socket.write(`HTTP/1.1 101 Switching Protocols\r\n${Object.entries(response.headers).map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(", ") : value}\r\n`).join("")}\r\n`);
      if (peerHead.length) socket.write(peerHead);
      if (head.length) peer.write(head);
      socket.on("error", () => peer.destroy());
      peer.on("error", () => socket.destroy());
      socket.once("close", () => peer.destroy());
      peer.once("close", () => socket.destroy());
      socket.pipe(peer).pipe(socket);
    });
    upstream.once("response", (response) => { socket.end(`HTTP/1.1 ${response.statusCode ?? 502} Rejected\r\nConnection: close\r\n\r\n`); response.resume(); });
    upstream.once("error", () => socket.destroy());
    socket.once("close", () => upstream.destroy());
    upstream.end();
  }

  async close(): Promise<void> {
    for (const socket of this.sockets) socket.destroy();
    await new Promise<void>((accept) => this.server.close(() => accept()));
  }
}
