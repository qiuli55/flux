import { spawn, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { access, mkdir, readFile, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { WebContentsView, type BrowserWindow, type Rectangle, type Session } from "electron";
import { unusedPort } from "./server.js";
import { writeIdeHandoff } from "./nativeIde.js";
import type { NativeIdeRequest } from "./contracts.js";

const WEBVIEW_PRE = "out/vs/workbench/contrib/webview/browser/pre";
const WEBVIEW_ASSET = /^\/(?:insider|stable)\/[\da-f]{40}\/out\/vs\/workbench\/contrib\/webview\/browser\/pre\/(index\.html|fake\.html|service-worker\.js)$/;

function serveBundledWebview(session: Session, runtime: string) {
  if (session.protocol.isProtocolHandled("https")) return;
  // Keep each webview on its own secure origin while using the assets from the pinned build.
  session.protocol.handle("https", async (request) => {
    const url = new URL(request.url);
    const name = /^[a-z\d]+\.vscode-cdn\.net$/.test(url.hostname) ? WEBVIEW_ASSET.exec(url.pathname)?.[1] : undefined;
    if (!name || request.method !== "GET") return session.fetch(request, { bypassCustomProtocolHandlers: true });
    const contents = await readFile(join(runtime, WEBVIEW_PRE, name));
    return new Response(new Uint8Array(contents), {
      headers: { "Content-Type": name.endsWith(".js") ? "text/javascript" : "text/html; charset=utf-8" },
    });
  });
}

export async function findEmbeddedRuntime(resources: string, repoRoot: string): Promise<string | null> {
  const override = process.env.FLUX_EMBEDDED_IDE_PATH?.trim();
  for (const path of override ? [resolve(override)] : [join(resources, "ide-web"), join(repoRoot, "apps/desktop/runtime/ide-web")]) {
    try {
      await Promise.all([access(join(path, "out/server-main.js")), access(join(path, process.platform === "win32" ? "node.exe" : "node"))]);
      return path;
    } catch {
      // The runtime can be supplied by either the installer or the development build.
    }
  }
  return null;
}

export function embeddedBounds(value: unknown, size: number[]): Rectangle {
  if (!value || typeof value !== "object") throw new Error("无效的 IDE 显示区域");
  const rectangle = value as Rectangle;
  const [width, height] = size;
  for (const key of ["x", "y", "width", "height"] as const) {
    if (!Number.isFinite(rectangle[key])) throw new Error("无效的 IDE 显示区域");
  }
  const x = Math.max(0, Math.min(width, Math.round(rectangle.x)));
  const y = Math.max(0, Math.min(height, Math.round(rectangle.y)));
  return { x, y, width: Math.max(0, Math.min(width - x, Math.round(rectangle.width))), height: Math.max(0, Math.min(height - y, Math.round(rectangle.height))) };
}

export class EmbeddedIde {
  private view?: WebContentsView;
  private process?: ChildProcess;
  private origin?: string;
  private token?: string;
  private root?: string;
  private lastSelection?: string;
  private stopped = false;
  private visible = false;
  private closeJob?: Promise<void>;

  constructor(private readonly window: BrowserWindow, private readonly runtime: string, private readonly directory: string) {}

  layout(bounds: Rectangle) {
    this.view?.setBounds(bounds);
  }

  hide() {
    this.visible = false;
    const contents = this.view?.webContents;
    const wasFocused = contents && !contents.isDestroyed() && contents.isFocused();
    this.view?.setVisible(false);
    if (wasFocused && !this.window.isDestroyed()) this.window.webContents.focus();
  }

  async show(root: string, backendOrigin: string, selection: NativeIdeRequest, bounds: Rectangle) {
    this.visible = true;
    const key = JSON.stringify([root, backendOrigin, selection]);
    const handoff = join(this.directory, "handoff.json");
    if (key !== this.lastSelection || !this.origin) {
      await writeIdeHandoff(this.directory, root, backendOrigin, selection);
      this.lastSelection = key;
    }
    if (!this.origin) await this.start(handoff);
    if (this.stopped || !this.origin || this.window.isDestroyed()) throw new Error("Flux IDE 已关闭");
    if (!this.view) {
      const view = new WebContentsView({
        webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, partition: "persist:flux-embedded-ide" },
      });
      view.setVisible(false);
      serveBundledWebview(view.webContents.session, this.runtime);
      view.webContents.session.setPermissionRequestHandler((_contents, _permission, reply) => reply(false));
      view.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
      view.webContents.on("will-navigate", (event, url) => {
        if (new URL(url).origin !== this.origin) event.preventDefault();
      });
      this.window.contentView.addChildView(view);
      this.view = view;
    }
    this.layout(bounds);
    if (this.root !== root) {
      const url = new URL(this.origin);
      url.searchParams.set("tkn", this.token!);
      // The web workbench builds a remote URI from this query value.
      // Windows drive paths must use its slash-prefixed URI path form.
      const folder = process.platform === "win32" ? decodeURIComponent(pathToFileURL(root).pathname) : root;
      url.searchParams.set("folder", folder);
      await this.view.webContents.loadURL(url.href);
      this.root = root;
    }
    this.view.setVisible(this.visible);
  }

  private async start(handoff: string) {
    const port = await unusedPort();
    const origin = `http://127.0.0.1:${port}`;
    const token = randomBytes(32).toString("hex");
    const tokenFile = join(this.directory, "connection-token");
    const profile = join(this.directory, "profile");
    await mkdir(profile, { recursive: true });
    await writeFile(tokenFile, token, { mode: 0o600 });
    if (this.stopped) throw new Error("Flux IDE 已关闭");
    const env: NodeJS.ProcessEnv = { ...process.env, FLUX_DESKTOP_IDE_HANDOFF: handoff };
    delete env.ELECTRON_RUN_AS_NODE;
    delete env.FLUX_AUTH_TOKEN;
    delete env.FLUX_SERVER_URL;
    const child = spawn(join(this.runtime, process.platform === "win32" ? "node.exe" : "node"), [
      join(this.runtime, "out/server-main.js"),
      "--host", "127.0.0.1", "--port", String(port), "--connection-token-file", tokenFile,
      "--server-data-dir", this.directory, "--user-data-dir", profile,
      "--extensions-dir", join(this.runtime, "extensions"),
      "--telemetry-level", "off", "--accept-server-license-terms",
    ], { cwd: this.runtime, env, stdio: "ignore", windowsHide: true, detached: process.platform !== "win32" });
    this.process = child;
    let failure: Error | undefined;
    const exited = () => {
      if (this.process !== child) return;
      this.process = undefined;
      this.origin = undefined;
      this.root = undefined;
      this.view?.setVisible(false);
    };
    child.once("error", (error) => { failure = error; exited(); });
    child.once("exit", exited);
    try {
      for (let count = 0; count < 60; count++) {
        if (failure) throw failure;
        if (this.stopped || this.process !== child) throw new Error("Code - OSS 扩展宿主已退出");
        const status = await fetch(`${origin}/?tkn=${token}`, { redirect: "manual", signal: AbortSignal.timeout(500) })
          .then((response) => response.status, () => 0);
        if (status === 302) { this.origin = origin; this.token = token; return; }
        await delay(150);
      }
      throw new Error("Code - OSS 工作台启动超时");
    } catch (error) {
      await this.stopProcess();
      throw error;
    }
  }

  private async stopProcess() {
    const pid = this.process?.pid;
    if (!pid) return;
    if (process.platform === "win32") {
      await new Promise<void>((done) => {
        const kill = spawn("taskkill", ["/t", "/f", "/pid", String(pid)], { windowsHide: true, stdio: "ignore" });
        kill.once("error", () => done());
        kill.once("exit", () => done());
      });
    } else {
      try { process.kill(-pid, "SIGTERM"); } catch { /* Host already stopped. */ }
    }
  }

  close(): Promise<void> {
    if (this.closeJob) return this.closeJob;
    this.stopped = true;
    if (this.view && !this.view.webContents.isDestroyed()) this.view.webContents.close();
    this.closeJob = this.stopProcess();
    return this.closeJob;
  }
}
