import { spawn } from "node:child_process";
import { app, BrowserWindow, desktopCapturer, dialog, ipcMain, Menu, screen, shell, WebContentsView, type IpcMainEvent, type IpcMainInvokeEvent } from "electron";
import { access, mkdir } from "node:fs/promises";
import { dirname, isAbsolute, join } from "node:path";
import { fileURLToPath } from "node:url";
import { BackendHost } from "./backend.js";
import {
  attachBrowserNavigationGuard,
  BROWSER_HOME,
  emptyBrowserState,
  resolveBrowserUrl,
  resolveHttpUrl,
  viewBounds,
  type ViewRect,
} from "./browser.js";
import { dataDirectory, findPython, loadPreferences, savePreferences } from "./config.js";
import type { DesktopPreferences, DesktopState } from "./contracts.js";
import { desktopInputCommand } from "./desktopInput.js";
import {
  AGENT_BROWSER_NO_SURFACE_MESSAGE,
  WINDOW_SHARE_UNSUPPORTED_FAILURE,
  browserCommandFailure,
  clampPoint,
  cropBoxForRegion,
  filterShareSources,
  findShareDisplay,
  geometryForSource,
  planAgentBrowserPlacement,
  resolveShareRegion,
  selectShareSource,
  windowShareSupport,
  type ShareInfo,
  type ShareRegion,
  type WindowShareSupport,
} from "./desktopControl.js";
import { DesktopHostClient, type DesktopCommand } from "./host.js";
import { unusedPort, WorkbenchServer } from "./server.js";
import { chromeTheme, menuRequest, windowChrome } from "./chrome.js";
import { launchNativeIde, nativeIdeRequest } from "./nativeIde.js";
import { builtinDeviceId } from "./builtinDevice.js";
import { EmbeddedIde, embeddedBounds, findEmbeddedRuntime } from "./embeddedIde.js";
import type { NativeIdeRequest } from "./contracts.js";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, "../../..");
const dataDir = dataDirectory();
const desktopDir = join(dataDir, "desktop");
const prefsFile = join(desktopDir, "preferences.json");
const deviceCredentialsFile = join(dataDir, "device-credentials");
app.setName("Flux");
app.setAppUserModelId("top.qiuli55.flux");
app.setPath("userData", desktopDir);
app.setPath("sessionData", join(desktopDir, "session"));
app.setPath("crashDumps", join(desktopDir, "crashes"));
app.setAppLogsPath(join(desktopDir, "logs"));
app.commandLine.appendSwitch("disk-cache-dir", join(desktopDir, "cache"));

let mainWindow: BrowserWindow | null = null;
let server: WorkbenchServer | null = null;
let backend: BackendHost | null = null;
let prefs: DesktopPreferences = {};
let state: DesktopState = { phase: "starting", message: "正在准备本地工作台…", logs: [], dataDir };
let restarting = false;
let quitting = false;
let closed = false;
let saveQueue = Promise.resolve();
let nativeIdeQueue = Promise.resolve();
let embeddedIde: EmbeddedIde | undefined;
let embeddedQueue = Promise.resolve();
let embeddedGeneration = 0;

const nativeOptions = { dataDir, repoRoot, resourcesDir: process.resourcesPath };

async function localBackendData<T>(path: string): Promise<T> {
  const response = await fetch(`${backendOrigin}/api/v1/${path}`, { signal: AbortSignal.timeout(10_000) });
  const payload = await response.json() as { success?: boolean; data?: T; message?: string };
  if (!response.ok || !payload.success || payload.data == null) throw new Error(payload.message || "无法读取当前工作区");
  return payload.data;
}

async function resolveIdeSelection(selection: NativeIdeRequest) {
  if (quitting || state.phase !== "ready") throw new Error("请等待本地服务连接完成");
  if (selection.changeId) {
    const change = await localBackendData<{ task_id: string | null; project_id: string | null }>(`workspace/changes/${selection.changeId}`);
    selection.taskId = change.task_id ?? selection.taskId;
    selection.projectId = change.project_id ?? selection.projectId;
  }
  if (selection.taskId) {
    const task = await localBackendData<{ project_id: string | null }>(`tasks/${selection.taskId}`);
    if (task.project_id && selection.projectId && task.project_id !== selection.projectId) throw new Error("当前任务与项目不一致");
    selection.projectId = task.project_id ?? selection.projectId;
  }
  if (selection.projectId) await localBackendData(`projects/${selection.projectId}`);
  return localBackendData<{ root: string }>("workspace/root");
}

function desktopViewBounds(event: IpcMainInvokeEvent, window: BrowserWindow, bounds: unknown) {
  const zoom = event.sender.getZoomFactor();
  const rectangle = embeddedBounds(bounds, window.getContentSize().map((size) => size / zoom));
  return {
    x: Math.round(rectangle.x * zoom), y: Math.round(rectangle.y * zoom),
    width: Math.round(rectangle.width * zoom), height: Math.round(rectangle.height * zoom),
  };
}

/* ------------------------------------------------------------------ *
 * 桌面宿主 / 内置浏览器 / 桌面控制（R8）
 * ------------------------------------------------------------------ */

type BrowserState = ReturnType<typeof emptyBrowserState> & { active?: boolean; session_key?: string };
type ShareSource = Awaited<ReturnType<typeof desktopCapturer.getSources>>[number];

let hostClient: DesktopHostClient | null = null;
let userBrowserView: WebContentsView | null = null;
let userBrowserBounds: ViewRect | null = null;
let userBrowserState: BrowserState = emptyBrowserState();
const agentBrowserViews = new Map<string, WebContentsView>();
/** 每个 Agent 会话当前把 WebContentsView 挂在哪个表面：主窗口侧栏 / 某个独立弹窗。 */
const agentViewHosts = new Map<string, "main" | BrowserWindow>();
const agentBrowserWindows = new Map<string, BrowserWindow>();
let agentBrowserBounds: ViewRect | null = null;

/** 当前环境对「单独分享窗口」的支持情况（决定分享源 / 系统选择器 / 界面文案）。 */
function currentWindowShareSupport(): WindowShareSupport {
  return windowShareSupport({
    platform: process.platform,
    display: process.env.DISPLAY,
    waylandDisplay: process.env.WAYLAND_DISPLAY,
    sessionType: process.env.XDG_SESSION_TYPE,
  });
}

/** 当前环境能否可靠定位单个窗口（决定分享源是否包含窗口）。 */
function windowSharingAvailable(): boolean {
  return currentWindowShareSupport().supported;
}

/** 弹出失败后停止该会话的浏览器操作；browser.close 仍可清理。 */
const agentBrowserFailures = new Map<string, string>();
let lastShareSources: ShareSource[] = [];
let pendingShare: {
  resolve: (info: ShareInfo) => void;
  reject: (error: Error) => void;
} | null = null;
let pendingSourceResolve: ((source: ShareSource | null) => void) | null = null;
let activeShareSession: string | null = null;
const configuredDisplayMediaSessions = new WeakSet<Electron.Session>();


function persist(): Promise<void> {
  const value = structuredClone(prefs);
  saveQueue = saveQueue.catch(() => undefined).then(() => savePreferences(prefsFile, value));
  return saveQueue;
}

function broadcast(next: DesktopState): void {
  state = next;
  for (const win of BrowserWindow.getAllWindows()) win.webContents.send("desktop:state-changed", state);
}

function trusted(event: IpcMainInvokeEvent | IpcMainEvent): void {
  const frame = event.senderFrame;
  if (!server || !frame || frame !== event.sender.mainFrame || new URL(frame.url).origin !== server.origin) {
    throw new Error("桌面操作只能从 Flux 工作台发起");
  }
}

function blockedOrigins(): string[] {
  return [server?.origin ?? "", backendOrigin].filter(Boolean);
}

function emitUserBrowserState(): void {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.webContents.send("desktop:user-browser-state", userBrowserState);
}

function agentState(sessionKey: string, active: boolean): BrowserState {
  const view = agentBrowserViews.get(sessionKey);
  if (!view) {
    return { ...emptyBrowserState(), active, session_key: sessionKey } as BrowserState;
  }
  const wc = view.webContents;
  return {
    active,
    session_key: sessionKey,
    url: wc.getURL(),
    title: wc.getTitle(),
    can_go_back: wc.canGoBack(),
    can_go_forward: wc.canGoForward(),
    loading: wc.isLoading(),
  } as BrowserState;
}

function emitAgentBrowserState(sessionKey: string, active: boolean): void {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  mainWindow.webContents.send("desktop:agent-browser", agentState(sessionKey, active));
}

function wireBrowserState(view: WebContentsView, update: () => void): void {
  const wc = view.webContents;
  for (const event of ["did-navigate", "did-navigate-in-page", "did-start-loading", "did-stop-loading", "page-title-updated"] as const) {
    wc.on(event as never, (() => update()) as never);
  }
}

/**
 * 正在等待导航结果的 loadUrl 回调：守卫一旦拦截，立刻用中文失败，
 * 不必等到 20 秒超时，也不把取消导航包装成含糊的加载错误码。
 */
const browserNavigationBlockHandlers = new WeakMap<Electron.WebContents, Set<(message: string) => void>>();

function notifyBrowserNavigationBlocked(wc: Electron.WebContents, message: string): void {
  const handlers = browserNavigationBlockHandlers.get(wc);
  if (!handlers) return;
  for (const handler of [...handlers]) handler(message);
}

function makeBrowserView(partition: string, label: "user" | "agent"): WebContentsView {
  const view = new WebContentsView({
    webPreferences: {
      partition,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  });
  view.setBackgroundColor("#ffffff");
  view.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  // 用户内置浏览器与 Agent 浏览器共用同一套拦截规则，只是中文文案按场景区分。
  attachBrowserNavigationGuard(view.webContents, blockedOrigins, {
    label,
    onBlocked: (message) => notifyBrowserNavigationBlocked(view.webContents, message),
  });
  return view;
}

function ensureUserBrowser(): WebContentsView {
  if (userBrowserView && !userBrowserView.webContents.isDestroyed()) return userBrowserView;
  const view = makeBrowserView("persist:flux-user-browser", "user");
  wireBrowserState(view, () => {
    const wc = view.webContents;
    userBrowserState = {
      url: wc.getURL(),
      title: wc.getTitle(),
      can_go_back: wc.canGoBack(),
      can_go_forward: wc.canGoForward(),
      loading: wc.isLoading(),
    };
    emitUserBrowserState();
  });
  userBrowserView = view;
  if (mainWindow) mainWindow.contentView.addChildView(view);
  view.setVisible(Boolean(userBrowserBounds));
  if (userBrowserBounds) view.setBounds(userBrowserBounds);
  return view;
}

function agentView(sessionKey: string): WebContentsView {
  const existing = agentBrowserViews.get(sessionKey);
  if (existing && !existing.webContents.isDestroyed()) return existing;
  // Agent 与用户浏览器、系统浏览器完全隔离：自己的 partition、自己的视图。
  const view = makeBrowserView(
    `persist:flux-agent-browser-${sessionKey.replace(/[^a-zA-Z0-9_-]/g, "-")}`,
    "agent",
  );
  wireBrowserState(view, () => emitAgentBrowserState(sessionKey, true));
  view.webContents.on("did-finish-load", () => emitAgentBrowserState(sessionKey, true));
  agentBrowserViews.set(sessionKey, view);
  if (mainWindow) mainWindow.contentView.addChildView(view);
  agentViewHosts.set(sessionKey, "main");
  view.setVisible(false);
  emitAgentBrowserState(sessionKey, true);
  return view;
}

function closeAgentWindow(sessionKey: string): void {
  const win = agentBrowserWindows.get(sessionKey);
  agentBrowserWindows.delete(sessionKey);
  if (win && !win.isDestroyed()) win.close();
}

function detachAgentView(sessionKey: string, view: WebContentsView): void {
  const host = agentViewHosts.get(sessionKey);
  if (host === "main") {
    if (mainWindow) {
      try { mainWindow.contentView.removeChildView(view); } catch { /* already detached */ }
    }
  } else if (host && !host.isDestroyed()) {
    try { host.contentView.removeChildView(view); } catch { /* already detached */ }
  }
}

function destroyAgentView(sessionKey: string): void {
  const view = agentBrowserViews.get(sessionKey);
  if (!view) return;
  agentBrowserViews.delete(sessionKey);
  detachAgentView(sessionKey, view);
  agentViewHosts.delete(sessionKey);
  closeAgentWindow(sessionKey);
  if (!view.webContents.isDestroyed()) view.webContents.close();
  emitAgentBrowserState(sessionKey, false);
}

/** 等待渲染进程上报侧栏可视区域（最多 1.5 秒）；没有就返回 null。 */
async function waitForSidebarBounds(): Promise<ViewRect | null> {
  const deadline = Date.now() + 1500;
  while (!agentBrowserBounds && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  return agentBrowserBounds;
}

function ensureAgentWindow(sessionKey: string): BrowserWindow {
  const existing = agentBrowserWindows.get(sessionKey);
  if (existing && !existing.isDestroyed()) return existing;
  // 纸白石墨的独立窗口：只作为 Agent 浏览器视图的可见容器。
  const win = new BrowserWindow({
    ...windowChrome(process.platform),
    title: "Agent 浏览器",
    width: 1000,
    height: 760,
    minWidth: 480,
    minHeight: 360,
    backgroundColor: "#f6f4ef",
    show: false,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  finishWindowChrome(win);
  const fit = () => {
    const view = agentBrowserViews.get(sessionKey);
    if (!view || win.isDestroyed()) return;
    const [width, height] = win.getContentSize();
    view.setBounds({ x: 0, y: 0, width, height });
  };
  win.on("resize", fit);
  win.on("closed", () => {
    if (agentBrowserWindows.get(sessionKey) === win) agentBrowserWindows.delete(sessionKey);
  });
  agentBrowserWindows.set(sessionKey, win);
  return win;
}

/** 把视图挂到主窗口侧栏；从独立窗口移回时关闭空白窗口。 */
function placeAgentViewInSidebar(sessionKey: string, view: WebContentsView, bounds: ViewRect): void {
  if (agentViewHosts.get(sessionKey) !== "main") {
    detachAgentView(sessionKey, view);
    closeAgentWindow(sessionKey);
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.contentView.addChildView(view);
    agentViewHosts.set(sessionKey, "main");
  }
  view.setBounds(bounds);
  view.setVisible(true);
}

/** 把视图放进独立窗口并显示 / 聚焦；创建或显示失败时抛中文错误。 */
function placeAgentViewInWindow(sessionKey: string, view: WebContentsView): void {
  let win: BrowserWindow;
  try {
    win = ensureAgentWindow(sessionKey);
  } catch (error) {
    throw new Error(
      `无法创建 Agent 浏览器窗口：${error instanceof Error ? error.message : String(error)}`,
    );
  }
  if (agentViewHosts.get(sessionKey) !== win) {
    detachAgentView(sessionKey, view);
    win.contentView.addChildView(view);
    agentViewHosts.set(sessionKey, win);
  }
  const [width, height] = win.getContentSize();
  view.setBounds({ x: 0, y: 0, width, height });
  view.setVisible(true);
  win.show();
  win.focus();
  if (win.isDestroyed() || !win.isVisible()) {
    throw new Error(AGENT_BROWSER_NO_SURFACE_MESSAGE);
  }
}

/**
 * 让 Agent 浏览器在用户眼前：侧栏可见就留在侧栏；否则必须弹出独立窗口。
 * 绝不把视图偷偷叠到非 Solo 页面上继续操作。
 */
async function presentAgentView(sessionKey: string, view: WebContentsView): Promise<void> {
  const sidebar = await waitForSidebarBounds();
  const existingWindow = agentBrowserWindows.get(sessionKey);
  const placement = planAgentBrowserPlacement({
    sidebarBounds: sidebar,
    canCreateWindow: app.isReady(),
    hasWindow: Boolean(existingWindow && !existingWindow.isDestroyed()),
  });
  if (placement.mode === "reject") throw new Error(placement.message);
  if (placement.mode === "sidebar") {
    placeAgentViewInSidebar(sessionKey, view, placement.bounds);
    return;
  }
  placeAgentViewInWindow(sessionKey, view);
}

async function loadUrl(view: WebContentsView, url: string): Promise<void> {
  await new Promise<void>((resolve, reject) => {
    const wc = view.webContents;
    let settled = false;
    const handlers =
      browserNavigationBlockHandlers.get(wc) ?? new Set<(message: string) => void>();
    browserNavigationBlockHandlers.set(wc, handlers);

    const cleanup = () => {
      clearTimeout(timer);
      wc.removeListener("did-finish-load", ok);
      wc.removeListener("did-fail-load", fail as never);
      handlers.delete(onBlocked);
    };
    const succeed = () => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve();
    };
    const failWith = (message: string, stopNavigation = false) => {
      if (settled) return;
      settled = true;
      cleanup();
      if (stopNavigation) {
        try { wc.stop(); } catch { /* 导航已停止 */ }
      }
      reject(new Error(message));
    };
    const timer = setTimeout(() => failWith("页面加载超时，操作未完成。"), 20_000);
    const ok = () => succeed();
    const fail = (_event: Electron.Event, code: number, description: string, _url: string, isMainFrame: boolean) => {
      if (!isMainFrame) return;
      failWith(`页面加载失败（${code} ${description}），操作未完成。`);
    };
    // 守卫在 will-navigate / will-redirect 命中时立即让本次加载中文失败；
    // 若随后 did-fail-load 因取消导航（-3）触发，settled 保证不会覆盖这条原因。
    const onBlocked = (message: string) => failWith(message, true);

    handlers.add(onBlocked);
    wc.once("did-finish-load", ok);
    wc.once("did-fail-load", fail as never);
    void wc.loadURL(url).catch((error) => {
      failWith(error instanceof Error && error.message ? error.message : "页面加载失败，操作未完成。");
    });
  });
}

function browserResult(view: WebContentsView): Record<string, unknown> {
  const wc = view.webContents;
  return {
    url: wc.getURL(),
    title: wc.getTitle(),
    can_go_back: wc.canGoBack(),
    can_go_forward: wc.canGoForward(),
  };
}

async function runBrowserCommand(command: DesktopCommand): Promise<Record<string, unknown>> {
  const sessionKey = command.session_key;
  const kind = command.kind;
  if (kind === "browser.close") {
    agentBrowserFailures.delete(sessionKey);
    destroyAgentView(sessionKey);
    return { closed: true };
  }
  // 之前弹窗失败过：后续命令直接失败，绝不先偷偷新建一个看不见的视图继续跑。
  const blocked = browserCommandFailure(kind, agentBrowserFailures.get(sessionKey));
  if (blocked) throw new Error(blocked);
  const view = agentView(sessionKey);
  try {
    await presentAgentView(sessionKey, view);
  } catch (error) {
    // 用户看不见就不能继续操作：拆掉该会话并记住失败，不再导航 / 点击。
    const message =
      error instanceof Error && error.message ? error.message : AGENT_BROWSER_NO_SURFACE_MESSAGE;
    agentBrowserFailures.set(sessionKey, message);
    destroyAgentView(sessionKey);
    throw new Error(message);
  }
  const wc = view.webContents;
  const payload = command.payload;

  if (kind === "browser.open" || kind === "browser.navigate") {
    const resolved = resolveHttpUrl(String(payload.url ?? ""), blockedOrigins());
    if (!resolved.ok || !resolved.url) throw new Error(resolved.message ?? "地址无效");
    await loadUrl(view, resolved.url);
    return browserResult(view);
  }
  if (kind === "browser.back") {
    if (!wc.canGoBack()) throw new Error("Agent 浏览器没有可后退的历史。");
    wc.goBack();
    await new Promise((resolve) => setTimeout(resolve, 250));
    return { moved: "back", ...browserResult(view) };
  }
  if (kind === "browser.forward") {
    if (!wc.canGoForward()) throw new Error("Agent 浏览器没有可前进的历史。");
    wc.goForward();
    await new Promise((resolve) => setTimeout(resolve, 250));
    return { moved: "forward", ...browserResult(view) };
  }
  if (kind === "browser.reload") {
    wc.reload();
    await new Promise((resolve) => setTimeout(resolve, 250));
    return { reloaded: true, ...browserResult(view) };
  }
  if (kind === "browser.read") {
    // 只读提取，不开放任意脚本执行通道。
    const data = (await wc.executeJavaScript(
      "({ url: location.href, title: document.title, text: (document.body && document.body.innerText || '').slice(0, 8000) })",
      true,
    )) as { url?: string; title?: string; text?: string };
    return { url: data.url ?? wc.getURL(), title: data.title ?? wc.getTitle(), text: data.text ?? "" };
  }
  if (kind === "browser.screenshot") {
    const image = await wc.capturePage();
    const size = image.getSize();
    const png = image.toPNG();
    return {
      captured: true,
      url: wc.getURL(),
      title: wc.getTitle(),
      width: size.width,
      height: size.height,
      format: "png",
      bytes: png.byteLength,
      data_url: `data:image/png;base64,${png.toString("base64")}`,
    };
  }
  if (kind === "browser.click") {
    const bounds = view.getBounds();
    const point = clampPoint(payload.x, payload.y, bounds.width, bounds.height);
    const button = ["left", "right", "middle"].includes(String(payload.button)) ? String(payload.button) : "left";
    wc.sendInputEvent({ type: "mouseMove", x: point.x, y: point.y });
    wc.sendInputEvent({ type: "mouseDown", x: point.x, y: point.y, button: button as "left", clickCount: 1 });
    wc.sendInputEvent({ type: "mouseUp", x: point.x, y: point.y, button: button as "left", clickCount: 1 });
    return { clicked: true, x: point.x, y: point.y };
  }
  if (kind === "browser.type") {
    const text = String(payload.text ?? "");
    if (!text) throw new Error("要输入的文本不能为空。");
    wc.insertText(text);
    return { typed: true, length: text.length };
  }
  if (kind === "browser.scroll") {
    wc.sendInputEvent({
      type: "mouseWheel",
      x: 0,
      y: 0,
      deltaX: Number(payload.delta_x ?? 0),
      deltaY: Number(payload.delta_y ?? 0),
      canScroll: true,
    });
    return { scrolled: true };
  }
  throw new Error(`未知的浏览器命令：${kind}`);
}

/* ---------------- 桌面分享与输入注入 ---------------- */

async function chooseShareSource(): Promise<ShareSource | null> {
  const sources = await desktopCapturer.getSources({
    types: ["window", "screen"],
    thumbnailSize: { width: 160, height: 90 },
  });
  // 纯 Wayland / 没有 X11 显示服务器 / macOS 时定位不到单个窗口：只提供屏幕源，
  // 并在界面说明原因，绝不把注定失败的窗口塞给用户。
  const support = currentWindowShareSupport();
  const visible = filterShareSources(sources, support.supported);
  lastShareSources = visible;
  if (!mainWindow || mainWindow.isDestroyed()) return null;
  return await new Promise<ShareSource | null>((resolve) => {
    pendingSourceResolve = resolve;
    mainWindow!.webContents.send("desktop:share-source-request", {
      sources: visible.map((source) => ({
        id: source.id,
        name: source.name,
        kind: source.id.startsWith("screen:") ? "screen" : "window",
        thumbnail: source.thumbnail?.isEmpty() ? undefined : source.thumbnail?.toDataURL(),
      })),
      window_supported: support.supported,
      note: support.supported ? undefined : support.reason,
    });
    setTimeout(() => {
      if (pendingSourceResolve === resolve) {
        pendingSourceResolve = null;
        resolve(null);
      }
    }, 120_000);
  });
}

function configureDisplayMedia(win: BrowserWindow): void {
  const mediaSession = win.webContents.session;
  if (configuredDisplayMediaSessions.has(mediaSession)) return;
  configuredDisplayMediaSessions.add(mediaSession);
  // 能可靠分享单个窗口时才交给系统选择器（Windows）。
  // macOS / Linux 没有可靠的窗口定位：必须关掉系统选择器，走我们自己的
  // chooseShareSource + filterShareSources，只列屏幕源并显示中文说明，
  // 否则用户仍会在系统选择器里选到窗口，然后必然失败。
  const useSystemPicker = windowSharingAvailable();
  win.webContents.session.setDisplayMediaRequestHandler(
    async (_request, callback) => {
      try {
        const source = await chooseShareSource();
        if (!source) { callback({}); return; }
        callback({ video: source });
      } catch {
        callback({});
      }
    },
    { useSystemPicker },
  );
}

function regionForShare(info: ShareInfo): ShareRegion {
  const base = resolveShareRegion(info);
  if (base.kind === "screen") {
    const source = lastShareSources.find((item) => item.id === base.source_id);
    const displays = screen.getAllDisplays();
    const matched = source?.display_id
      ? displays.find((display) => String(display.id) === String(source.display_id))
      : undefined;
    // 系统选择器不会回传 source_id：按视频轨道的物理尺寸找唯一匹配的显示器；
    // 找不到唯一匹配就拒绝，绝不默认控制主屏（可能不是用户分享的那一块）。
    const tolerance = 4;
    const bySize = displays.filter(
      (display) =>
        Math.abs(Math.round(display.bounds.width * display.scaleFactor) - base.width) <= tolerance &&
        Math.abs(Math.round(display.bounds.height * display.scaleFactor) - base.height) <= tolerance,
    );
    const display =
      matched ??
      (bySize.length === 1 ? bySize[0] : displays.length === 1 ? displays[0] : undefined);
    if (!display) {
      throw new Error("无法确定用户分享的是哪一块屏幕，请重新分享或改分享一个窗口。");
    }
    return {
      ...base,
      x: display.bounds.x,
      y: display.bounds.y,
      width: display.bounds.width,
      height: display.bounds.height,
      scale_factor: display.scaleFactor,
      label: base.label || source?.name || display.label,
    };
  }
  // 窗口：宽高来自视频轨道（物理像素），换算回 DIP；窗口原点由注入器按标题解析。
  // 当前环境无法可靠定位窗口时明确失败并停止：绝不悄悄改成分享整个桌面。
  if (!windowSharingAvailable()) {
    throw new Error(WINDOW_SHARE_UNSUPPORTED_FAILURE);
  }
  // 没有窗口标题就无法确定范围，直接拒绝而不是默认整屏。
  if (!base.label) {
    throw new Error("无法确定用户分享的窗口范围，请重新分享并选择窗口。");
  }
  const scale = screen.getPrimaryDisplay().scaleFactor;
  return {
    ...base,
    x: 0,
    y: 0,
    width: Math.max(1, Math.round(base.width / scale)),
    height: Math.max(1, Math.round(base.height / scale)),
    scale_factor: scale,
  };
}

async function requestShare(sessionKey: string): Promise<ShareRegion> {
  if (!mainWindow || mainWindow.isDestroyed()) throw new Error("需要电脑：桌面窗口不可用。");
  if (pendingShare) throw new Error("已经有一个分享请求正在等待用户选择。");
  const info = await new Promise<ShareInfo>((resolve, reject) => {
    pendingShare = { resolve, reject };
    // 在系统选择器 / 自定义列表出现之前就把能力告诉界面：
    // 不能单独分享窗口时，按钮和说明立即改成「屏幕或区域」。
    const support = currentWindowShareSupport();
    mainWindow!.webContents.send("desktop:share-requested", {
      request_id: sessionKey,
      session_key: sessionKey,
      window_supported: support.supported,
      note: support.supported ? undefined : support.reason,
    });
    setTimeout(() => {
      if (pendingShare?.resolve === resolve) {
        pendingShare = null;
        // 后端命令 30 秒超时；这里提前结束，避免用户选了但结果已经没人接收。
        mainWindow?.webContents.send("desktop:share-ended");
        reject(new Error("用户没有在限定时间内分享窗口或屏幕，操作未完成。"));
      }
    }, 25_000);
  });
  pendingShare = null;
  if (!info.granted) {
    mainWindow?.webContents.send("desktop:share-ended");
    throw new Error(String(info.message || "用户取消了分享，Agent 不能操作桌面。"));
  }
  try {
    const region = regionForShare(info);
    activeShareSession = sessionKey;
    return region;
  } catch (error) {
    // 无法确定分享范围时不能让采集继续跑：立即通知渲染进程停掉媒体轨。
    mainWindow?.webContents.send("desktop:share-ended");
    throw error;
  }
}

async function runDesktopInput(payload: Record<string, unknown>): Promise<Record<string, unknown>> {
  // 正式包用打包好的 flux-backend（与本地后端同一套运行时），不依赖系统 Python；
  // 开发机用 .venv / 配置的 Python 跑同一个 desktop_entry.py --desktop-input。
  const python = app.isPackaged
    ? ""
    : await findPython(repoRoot).catch(() => {
        throw new Error("开发环境未找到后端 Python，无法执行桌面输入。");
      });
  const { command, args } = desktopInputCommand({
    packaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    platform: process.platform,
    desktopEntry: join(repoRoot, "backend/desktop_entry.py"),
    python,
  });
  if (app.isPackaged) {
    await access(command).catch(() => {
      throw new Error("当前安装缺少桌面输入运行时，无法执行桌面操作。");
    });
  }
  const env = app.isPackaged
    ? process.env
    : { ...process.env, PYTHONPATH: join(repoRoot, "backend") };
  return await new Promise<Record<string, unknown>>((resolve, reject) => {
    const child = spawn(command, args, {
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
      env,
      cwd: app.isPackaged ? undefined : join(repoRoot, "backend"),
    });
    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => {
      child.kill();
      reject(new Error("桌面输入执行超时，操作未完成。"));
    }, 15_000);
    child.stdout?.on("data", (chunk: Buffer) => { stdout += chunk.toString("utf8"); });
    child.stderr?.on("data", (chunk: Buffer) => { stderr += chunk.toString("utf8"); });
    child.once("error", (error) => { clearTimeout(timer); reject(new Error(`桌面输入无法启动：${error.message}`)); });
    child.once("exit", (code) => {
      clearTimeout(timer);
      try {
        const parsed = JSON.parse(stdout.trim() || "{}") as Record<string, unknown>;
        if (code === 0 && parsed.ok !== false) resolve(parsed);
        else reject(new Error(String(parsed.message || stderr.trim() || "桌面输入执行失败，操作未完成。")));
      } catch {
        reject(new Error(stderr.trim() || "桌面输入返回了无法解析的结果，操作未完成。"));
      }
    });
    child.stdin?.on("error", () => undefined);
    child.stdin?.end(JSON.stringify(payload));
  });
}

async function runDesktopCommand(command: DesktopCommand): Promise<Record<string, unknown>> {
  if (command.kind === "browser.open" || command.kind === "browser.navigate" ||
      command.kind === "browser.back" || command.kind === "browser.forward" ||
      command.kind === "browser.reload" || command.kind === "browser.read" ||
      command.kind === "browser.screenshot" || command.kind === "browser.click" ||
      command.kind === "browser.type" || command.kind === "browser.scroll" ||
      command.kind === "browser.close") {
    return await runBrowserCommand(command);
  }
  if (command.kind === "desktop.share") {
    const region = await requestShare(command.session_key);
    return { shared: true, ...region };
  }
  if (command.kind === "desktop.share.end") {
    activeShareSession = null;
    // 若用户还在选择窗口 / 屏幕，直接取消挂起的分享，避免继续采集。
    pendingShare?.reject(new Error("分享已被结束，操作未完成。"));
    pendingShare = null;
    pendingSourceResolve?.(null);
    pendingSourceResolve = null;
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("desktop:share-ended");
    return { shared: false, ended: true };
  }
  if (command.kind === "desktop.input") {
    return await runDesktopInput(command.payload);
  }
  if (command.kind === "desktop.screenshot") {
    const region = command.payload.region as ShareRegion | undefined;
    if (!region) throw new Error("没有可截图的分享范围，桌面截图未完成。");
    const displays = screen.getAllDisplays();
    // 缩略图至少要覆盖被分享屏幕的物理尺寸，裁剪出来才是真实画面而不是放大图。
    const matchedDisplay = findShareDisplay(region, displays);
    const regionWidth = Math.max(1, Math.round(region.width * region.scale_factor));
    const regionHeight = Math.max(1, Math.round(region.height * region.scale_factor));
    const thumbnailSize = {
      width: matchedDisplay
        ? Math.max(regionWidth, Math.round(matchedDisplay.bounds.width * matchedDisplay.scaleFactor))
        : regionWidth,
      height: matchedDisplay
        ? Math.max(regionHeight, Math.round(matchedDisplay.bounds.height * matchedDisplay.scaleFactor))
        : regionHeight,
    };
    // 每次都重新拉全部源，按 source_id / 标题 / 显示器精确匹配，绝不拿第一个源充数。
    const sources = await desktopCapturer.getSources({ types: ["window", "screen"], thumbnailSize });
    const source = selectShareSource(sources, region, displays);
    if (region.kind === "window" && source.id.startsWith("screen:")) {
      throw new Error("被分享的窗口与采集源不一致，桌面截图未完成。");
    }
    if (region.kind === "screen" && !source.id.startsWith("screen:")) {
      throw new Error("被分享的屏幕与采集源不一致，桌面截图未完成。");
    }
    if (source.thumbnail.isEmpty()) throw new Error("桌面截图失败，采集源没有可用画面。");
    const box = cropBoxForRegion(
      region,
      geometryForSource(source, region, displays),
      source.thumbnail.getSize(),
    );
    const image = source.thumbnail.crop(box);
    if (image.isEmpty()) throw new Error("桌面截图失败，操作未完成。");
    const size = image.getSize();
    const png = image.toPNG();
    return {
      captured: true,
      width: size.width,
      height: size.height,
      format: "png",
      bytes: png.byteLength,
      data_url: `data:image/png;base64,${png.toString("base64")}`,
    };
  }
  throw new Error(`未知的桌面命令：${command.kind}`);
}

function startDesktopHost(): void {
  void hostClient?.stop();
  hostClient = new DesktopHostClient({
    origin: backendOrigin,
    handler: runDesktopCommand,
    onError: () => undefined,
  });
  hostClient.start();
}

async function stopDesktopHost(): Promise<void> {
  const current = hostClient;
  hostClient = null;
  await current?.stop();
}

async function openExternal(url: string): Promise<void> {
  const target = new URL(url);
  if (target.protocol === "https:" || (target.protocol === "http:" && ["localhost", "127.0.0.1"].includes(target.hostname))) {
    await shell.openExternal(target.toString());
  }
}

async function chooseWorkspace(): Promise<string | null> {
  if (!mainWindow || !server || !backend || state.phase !== "ready") throw new Error("请等待本地服务连接完成");
  const result = await dialog.showOpenDialog(mainWindow, {
    title: "打开 Flux 工作目录", properties: ["openDirectory"], defaultPath: prefs.workspaceRoot,
  });
  const root = result.filePaths[0];
  if (result.canceled || !root) return null;
  const response = await fetch(`${backendOrigin}/api/v1/workspace/root`, {
    method: "PUT", headers: { "Content-Type": "application/json", "X-Flux-Desktop": "1" },
    body: JSON.stringify({ root }), signal: AbortSignal.timeout(15_000),
  });
  const payload = await response.json() as { success?: boolean; data?: { root?: string }; message?: string; detail?: string };
  if (!response.ok || !payload.success || !payload.data?.root) throw new Error(payload.message || payload.detail || "工作目录切换失败");
  prefs.workspaceRoot = payload.data.root;
  await persist();
  for (const win of BrowserWindow.getAllWindows()) win.webContents.send("desktop:workspace-changed", prefs.workspaceRoot);
  return prefs.workspaceRoot;
}

async function beginLogin(provider?: "github" | "google"): Promise<void> {
  if (!server || state.phase !== "ready") throw new Error("本地服务尚未就绪");
  const response = await fetch(`${backendOrigin}/api/v1/cloud/session`, { signal: AbortSignal.timeout(20_000) });
  const payload = await response.json() as { data?: { login_url?: string } };
  if (!response.ok || !payload.data?.login_url) throw new Error("无法取得登录地址");
  const login = provider
    ? new URL(`${process.env.FLUX_CLOUD_BASE_URL ?? "https://flux.qiuli55.top"}/api/auth/oauth/${provider}/start`)
    : new URL(payload.data.login_url);
  login.searchParams.set("next", server.loginCallback());
  if (login.protocol !== "https:") throw new Error("账号云登录地址必须使用 HTTPS");
  await shell.openExternal(login.toString());
}

function installIpc(): void {
  ipcMain.handle("desktop:chrome-theme", (event, theme: unknown) => {
    trusted(event);
    const overlay = chromeTheme(theme);
    const win = BrowserWindow.fromWebContents(event.sender);
    if (win && process.platform !== "darwin") win.setTitleBarOverlay(overlay);
  });
  ipcMain.handle("desktop:show-menu", async (event, id: unknown, point: unknown) => {
    trusted(event);
    const win = BrowserWindow.fromWebContents(event.sender);
    if (!win) throw new Error("窗口已关闭");
    const [width, height] = win.getContentSize();
    const zoom = win.webContents.getZoomFactor();
    const request = menuRequest(id, point, width / zoom, height / zoom);
    const submenu = Menu.getApplicationMenu()?.getMenuItemById(request.id)?.submenu;
    if (!submenu) throw new Error("菜单暂不可用");
    await new Promise<void>((resolve) => submenu.popup({ window: win, x: Math.round(request.x * zoom), y: Math.round(request.y * zoom), callback: resolve }));
  });
  ipcMain.handle("desktop:state", (event) => { trusted(event); return state; });
  ipcMain.handle("desktop:restart", async (event) => { trusted(event); await restartBackend(); });
  ipcMain.handle("desktop:choose-workspace", async (event) => { trusted(event); return chooseWorkspace(); });
  // 文件库「在文件夹中显示」：只接受工作台发来的绝对路径，交给 Electron 原生 shell。
  ipcMain.handle("desktop:show-item-in-folder", (event, target: unknown) => {
    trusted(event);
    if (typeof target !== "string" || !target.trim() || !isAbsolute(target)) throw new Error("路径无效");
    shell.showItemInFolder(target);
  });
  ipcMain.handle("desktop:login", async (event, provider: unknown) => {
    trusted(event);
    if (provider !== undefined && provider !== "github" && provider !== "google") throw new Error("不支持的登录方式");
    await beginLogin(provider);
  });
  ipcMain.handle("desktop:builtin-device", async (event) => {
    trusted(event);
    const deviceId = await builtinDeviceId({
      cloud: process.env.FLUX_CLOUD_BASE_URL ?? "https://flux.qiuli55.top",
      sessionFile: join(dataDir, "cloud.json"),
      credentialsFile: deviceCredentialsFile,
      platform: process.platform,
    });
    return { deviceId };
  });
  ipcMain.handle("desktop:embedded-ide-available", async (event) => {
    trusted(event);
    return Boolean(await findEmbeddedRuntime(process.resourcesPath, repoRoot));
  });
  ipcMain.handle("desktop:embedded-ide-hide", (event) => {
    trusted(event);
    if (event.sender !== mainWindow?.webContents) return;
    embeddedGeneration++;
    embeddedIde?.hide();
  });
  ipcMain.handle("desktop:embedded-ide-layout", (event, bounds: unknown) => {
    trusted(event);
    if (!mainWindow || event.sender !== mainWindow.webContents) return;
    embeddedIde?.layout(desktopViewBounds(event, mainWindow, bounds));
  });
  ipcMain.handle("desktop:embedded-ide-show", (event, raw: unknown, bounds: unknown) => {
    trusted(event);
    const window = mainWindow;
    if (!window || event.sender !== window.webContents) throw new Error("请从 Flux 主窗口打开 IDE");
    const generation = ++embeddedGeneration;
    const selection = nativeIdeRequest(raw);
    const adjusted = desktopViewBounds(event, window, bounds);
    const job = embeddedQueue.catch(() => undefined).then(async () => {
      const runtime = await findEmbeddedRuntime(process.resourcesPath, repoRoot);
      if (!runtime) throw new Error("未安装同窗 Flux IDE 运行组件");
      const { root } = await resolveIdeSelection(selection);
      if (generation !== embeddedGeneration || window.isDestroyed()) return;
      embeddedIde ??= new EmbeddedIde(window, runtime, join(desktopDir, "embedded-ide"));
      await embeddedIde.show(root, backendOrigin, selection, adjusted);
    });
    embeddedQueue = job;
    return job;
  });
  ipcMain.handle("desktop:open-native-ide", (event, raw: unknown) => {
    trusted(event);
    if (event.sender !== mainWindow?.webContents) throw new Error("请从 Flux 主窗口打开 IDE");
    const selection = nativeIdeRequest(raw);
    const job = nativeIdeQueue.catch(() => undefined).then(async () => {
      const { root } = await resolveIdeSelection(selection);
      await launchNativeIde(nativeOptions, root, backendOrigin, selection);
    });
    nativeIdeQueue = job;
    return job;
  });

  // --- 用户内置浏览器：渲染进程只报容器位置与地址，视图与网络会话都在主进程 ---
  ipcMain.on("desktop:user-browser-bounds", (event, rect: unknown) => {
    try { trusted(event); } catch { return; }
    userBrowserBounds = rendererRect(BrowserWindow.fromWebContents(event.sender), rect);
    if (!userBrowserBounds) {
      userBrowserView?.setVisible(false);
      return;
    }
    const view = ensureUserBrowser();
    view.setBounds(userBrowserBounds);
    view.setVisible(true);
  });
  ipcMain.handle("desktop:user-browser-navigate", async (event, input: unknown) => {
    trusted(event);
    const result = resolveBrowserUrl(typeof input === "string" ? input : "", blockedOrigins());
    if (!result.ok || !result.url) return { ok: false, message: result.message ?? "地址无效" };
    const view = ensureUserBrowser();
    try {
      await loadUrl(view, result.url);
      return { ok: true, url: view.webContents.getURL() || result.url };
    } catch (error) {
      return { ok: false, message: error instanceof Error ? error.message : "无法打开该地址" };
    }
  });
  ipcMain.handle("desktop:user-browser-action", async (event, action: unknown) => {
    trusted(event);
    const view = ensureUserBrowser();
    const wc = view.webContents;
    if (action === "back") { if (wc.canGoBack()) wc.goBack(); return; }
    if (action === "forward") { if (wc.canGoForward()) wc.goForward(); return; }
    if (action === "reload") { wc.reload(); return; }
    if (action === "home") { await loadUrl(view, BROWSER_HOME); return; }
    throw new Error("未知的浏览器动作");
  });

  // --- Agent 浏览器：只接受渲染进程上报的可视区域；内容是后端命令驱动的 ---
  ipcMain.on("desktop:agent-browser-bounds", (event, rect: unknown) => {
    try { trusted(event); } catch { return; }
    agentBrowserBounds = rendererRect(BrowserWindow.fromWebContents(event.sender), rect);
    for (const [sessionKey, view] of agentBrowserViews) {
      // 已经弹到独立窗口的会话不受侧栏显示 / 隐藏影响，继续保持可见。
      const host = agentViewHosts.get(sessionKey);
      if (host !== "main" && host !== undefined) {
        emitAgentBrowserState(sessionKey, true);
        continue;
      }
      const existingWindow = agentBrowserWindows.get(sessionKey);
      const placement = planAgentBrowserPlacement({
        sidebarBounds: agentBrowserBounds,
        canCreateWindow: app.isReady(),
        hasWindow: Boolean(existingWindow && !existingWindow.isDestroyed()),
      });
      try {
        if (placement.mode === "sidebar") {
          placeAgentViewInSidebar(sessionKey, view, placement.bounds);
        } else if (placement.mode === "window") {
          // 侧栏不可见：立刻弹出可见窗口，绝不先隐藏、等下一次命令再弹。
          placeAgentViewInWindow(sessionKey, view);
        } else {
          throw new Error(placement.message);
        }
        emitAgentBrowserState(sessionKey, true);
      } catch (error) {
        // 弹不出来就立即停止该会话的浏览器操作，不保留 / 重建看不见的视图。
        const message =
          error instanceof Error && error.message ? error.message : AGENT_BROWSER_NO_SURFACE_MESSAGE;
        agentBrowserFailures.set(sessionKey, message);
        destroyAgentView(sessionKey);
      }
    }
  });

  // --- 分享：渲染进程负责系统选择器返回的媒体流，主进程只收范围元数据 ---
  ipcMain.handle("desktop:share-result", (event, info: unknown) => {
    trusted(event);
    if (!pendingShare) return false;
    const resolve = pendingShare.resolve;
    pendingShare = null;
    resolve((info && typeof info === "object" ? info : { granted: false }) as ShareInfo);
    return true;
  });
  ipcMain.handle("desktop:share-source-selected", (event, id: unknown) => {
    trusted(event);
    if (!pendingSourceResolve) return false;
    const resolve = pendingSourceResolve;
    pendingSourceResolve = null;
    const source = typeof id === "string" && id
      ? lastShareSources.find((item) => item.id === id) ?? null
      : null;
    resolve(source);
    return Boolean(source);
  });
  ipcMain.handle("desktop:share-end", async (event) => {
    trusted(event);
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.webContents.send("desktop:share-ended");
    if (activeShareSession) {
      const sessionKey = activeShareSession;
      activeShareSession = null;
      try {
        await fetch(`${backendOrigin}/api/v1/desktop/share/end`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Flux-Desktop": "1" },
          body: JSON.stringify({ session_key: sessionKey }),
          signal: AbortSignal.timeout(3000),
        });
      } catch { /* 桌面端已结束分享，后端记录清理失败不影响本地停止 */ }
    }
  });
}

function rendererRect(win: BrowserWindow | null, raw: unknown): ViewRect | null {
  if (!win || !raw || typeof raw !== "object") return null;
  const value = raw as Partial<ViewRect>;
  if (![value.x, value.y, value.width, value.height].every((item) => typeof item === "number")) return null;
  const [width, height] = win.getContentSize();
  return viewBounds(value as ViewRect, win.webContents.getZoomFactor(), width, height);
}

function menu(): void {
  const mac = process.platform === "darwin";
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(mac ? [{ label: "Flux", submenu: [{ role: "about" as const }, { type: "separator" as const }, { role: "hide" as const }, { role: "hideOthers" as const }, { role: "unhide" as const }, { type: "separator" as const }, { role: "quit" as const }] }] : []),
    { id: "file", label: "文件", submenu: [
      { label: "打开工作目录…", accelerator: "CmdOrCtrl+O", click: () => { void chooseWorkspace().catch(showError); } },
      { type: "separator" }, { role: mac ? "close" : "quit", label: mac ? "关闭窗口" : "退出 Flux" },
    ] },
    { id: "edit", label: "编辑", submenu: [{ role: "undo", label: "撤销" }, { role: "redo", label: "重做" }, { type: "separator" }, { role: "cut", label: "剪切" }, { role: "copy", label: "复制" }, { role: "paste", label: "粘贴" }, { role: "selectAll", label: "全选" }] },
    { id: "view", label: "视图", submenu: [
      { role: "reload", label: "刷新工作台" }, { role: "toggleDevTools", label: "开发者工具" },
      { type: "separator" }, { role: "resetZoom", label: "实际大小" }, { role: "zoomIn", label: "放大" }, { role: "zoomOut", label: "缩小" }, { role: "togglefullscreen", label: "切换全屏" },
    ] },
    { id: "help", label: "帮助", submenu: [
      { label: "重新连接本地服务", click: () => { void restartBackend().catch(showError); } },
      { label: "打开数据目录", click: () => { void shell.openPath(dataDir); } },
      { label: "Flux 项目", click: () => { void openExternal("https://github.com/qiuli55/flux"); } },
    ] },
  ]));
}

function finishWindowChrome(win: BrowserWindow): void {
  if (process.platform !== "darwin") {
    // Keep the native menu and its accelerators; only its separate row is hidden.
    win.setAutoHideMenuBar(false);
    win.setMenuBarVisibility(false);
  }
}

function showError(error: unknown): void { dialog.showErrorBox("Flux", error instanceof Error ? error.message : String(error)); }

async function createWindow(): Promise<void> {
  if (!server) return;
  const bounds = prefs.bounds;
  const visible = bounds && screen.getAllDisplays().some(({ workArea: area }) =>
    (bounds.x ?? area.x) < area.x + area.width - 80 && (bounds.x ?? area.x) + bounds.width > area.x + 80 &&
    (bounds.y ?? area.y) < area.y + area.height - 80 && (bounds.y ?? area.y) + bounds.height > area.y + 80);
  const win = new BrowserWindow({
    ...windowChrome(process.platform),
    icon: join(here, "../resources/icons/flux.png"),
    title: "Flux", width: bounds?.width ?? 1440, height: bounds?.height ?? 940,
    ...(visible && bounds ? { x: bounds.x, y: bounds.y } : {}),
    minWidth: 960, minHeight: 640, backgroundColor: "#f6f4ef", show: false,
    webPreferences: { preload: join(here, "preload.cjs"), contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: false },
  });
  mainWindow = win;
  finishWindowChrome(win);
  await win.webContents.session.cookies.set({ url: server.origin, ...server.cookie, httpOnly: true, sameSite: "strict", path: "/" });
  win.webContents.session.setPermissionRequestHandler((_webContents, _permission, callback) => callback(false));
  configureDisplayMedia(win);
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (server && new URL(url).origin === server.origin) {
      // 同源终端弹窗也使用相同的隔离设置；远程网页不附带 preload。
      return { action: "allow", overrideBrowserWindowOptions: { ...windowChrome(process.platform), icon: join(here, "../resources/icons/flux.png"), title: "Flux Terminal", width: 1100, height: 760, backgroundColor: "#f6f4ef", webPreferences: { preload: join(here, "preload.cjs"), contextIsolation: true, nodeIntegration: false, sandbox: true } } };
    }
    void openExternal(url).catch(() => undefined);
    return { action: "deny" };
  });
  win.webContents.on("did-create-window", (child) => finishWindowChrome(child));
  win.webContents.on("will-navigate", (event, url) => {
    if (server && new URL(url).origin !== server.origin) { event.preventDefault(); void openExternal(url).catch(() => undefined); }
  });
  win.webContents.on("did-navigate-in-page", (_event, url, isMainFrame) => {
    if (isMainFrame && new URL(url).pathname !== "/ide") {
      embeddedGeneration++;
      embeddedIde?.hide();
    }
  });
  win.webContents.on("did-start-navigation", (_event, _url, isInPlace, isMainFrame) => {
    if (isMainFrame && !isInPlace) {
      embeddedGeneration++;
      embeddedIde?.hide();
    }
  });
  const remember = () => {
    if (win.isDestroyed() || win.isMinimized()) return;
    prefs.bounds = { ...win.getNormalBounds(), maximized: win.isMaximized() };
    void persist().catch(() => undefined);
  };
  win.on("resize", remember); win.on("move", remember);
  win.on("close", remember);
  win.on("closed", () => {
    if (mainWindow === win) mainWindow = null;
    embeddedGeneration++;
    void embeddedIde?.close();
    embeddedIde = undefined;
    userBrowserView = null;
    userBrowserBounds = null;
    for (const sessionKey of [...agentBrowserViews.keys()]) destroyAgentView(sessionKey);
    for (const sessionKey of [...agentBrowserWindows.keys()]) closeAgentWindow(sessionKey);
    agentViewHosts.clear();
    agentBrowserBounds = null;
    pendingShare?.reject(new Error("桌面窗口已关闭，分享未完成。"));
    pendingShare = null;
    pendingSourceResolve?.(null);
    pendingSourceResolve = null;
    activeShareSession = null;
  });
  win.once("ready-to-show", () => { if (bounds?.maximized) win.maximize(); win.show(); });
  // The renderer warms while Python migrates. Its startup gate waits for ready
  // before mounting auth or issuing workspace requests, without a second navigation.
  await win.loadURL(`${server.origin}/solo`);
}

let backendOrigin = "";
async function restartBackend(): Promise<void> {
  if (restarting || quitting) return;
  restarting = true;
  try {
    await stopDesktopHost();
    await backend?.stop();
    broadcast({ phase: "starting", message: "正在准备本地运行环境…", logs: [], dataDir });
    const port = Number(new URL(backendOrigin).port);
    const executable = join(process.resourcesPath, "backend", process.platform === "win32" ? "flux-backend.exe" : "flux-backend");
    const command = app.isPackaged ? executable : await findPython(repoRoot);
    if (app.isPackaged) await access(command);
    await mkdir(join(dataDir, "workspace"), { recursive: true });
    await mkdir(join(dataDir, "dsh"), { recursive: true });
    await mkdir(join(dataDir, "dsh-workspace"), { recursive: true });
    const packagedDshBin = join(process.resourcesPath, "dsh-runtime", process.platform === "win32" ? "dsh.exe" : "dsh");
    const dshBin = process.env.DSH_BIN ?? (app.isPackaged && await access(packagedDshBin).then(() => true, () => false) ? packagedDshBin : undefined);
    const env = {
      ...process.env,
      PATH: process.env.FLUX_GIT_PATH ? `${dirname(process.env.FLUX_GIT_PATH)}${process.platform === "win32" ? ";" : ":"}${process.env.PATH ?? process.env.Path ?? ""}` : (process.env.PATH ?? process.env.Path),
      PYTHONPATH: app.isPackaged ? undefined : join(repoRoot, "backend"),
      PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8",
      FLUX_ENV: "local", FLUX_DATA_DIR: dataDir,
      FLUX_DATABASE_URL: `sqlite+aiosqlite:///${join(dataDir, "flux.db").replaceAll("\\", "/")}`,
      FLUX_WORKSPACE_ROOT: prefs.workspaceRoot || process.env.FLUX_WORKSPACE_ROOT || join(dataDir, "workspace"),
      FLUX_BACKUP_ROOT: join(dataDir, "backups"),
      FLUX_LOG_DIR: join(dataDir, "logs"), FLUX_CLOUD_SESSION_FILE: join(dataDir, "cloud.json"),
      FLUX_DEVICE_CREDENTIALS_FILE: deviceCredentialsFile,
      FLUX_COMMERCE_ENABLED: process.env.FLUX_COMMERCE_ENABLED ?? "1",
      FLUX_COMMERCE_PERSONAL_GATEWAY: process.env.FLUX_COMMERCE_PERSONAL_GATEWAY ?? "1",
      FLUX_COMMERCE_CATALOG_ENABLED: process.env.FLUX_COMMERCE_CATALOG_ENABLED ?? "1",
      FLUX_COMMERCE_CLOUD_MOCK: process.env.FLUX_COMMERCE_CLOUD_MOCK ?? "0",
      FLUX_KEY_VAULT_KEY_FILE: join(dataDir, "key-vault.key"),
      FLUX_MEMORY_PREFS_FILE: join(dataDir, "memory-prefs.json"),
      FLUX_COMPLETION_PREFS_FILE: join(dataDir, "completion-prefs.json"),
      FLUX_COMPLETION_STATS_FILE: join(dataDir, "completion-stats.json"),
      FLUX_DSH_HOME: join(dataDir, "dsh"), FLUX_DSH_WORKSPACE: join(dataDir, "dsh-workspace"),
      FLUX_DSH_ENABLED: process.env.FLUX_DSH_ENABLED ?? "1",
      ...(dshBin ? { DSH_BIN: dshBin } : {}),
      FLUX_UPLOADS_DIR: join(dataDir, "uploads"), FLUX_DELIVERIES_DIR: join(dataDir, "deliveries"),
      FLUX_CODEX_ACCOUNT_HOME: join(dataDir, "codex-account"), FLUX_CLAUDE_ACCOUNT_HOME: join(dataDir, "claude-account"),
      FLUX_GITHUB_ACCOUNT_FILE: join(dataDir, "github/account.json"),
      FLUX_MCP_CONNECTORS_FILE: join(dataDir, "mcp-connectors.json"),
      FLUX_BILLING_SYNC_FILE: join(dataDir, "billing-sync.json"),
      FLUX_BILLING_PLANS_FILE: join(dataDir, "billing-plans.json"), FLUX_BILLING_PRICES_FILE: join(dataDir, "billing-prices.json"),
      FLUX_DSH_MCP_URL: `${backendOrigin}/mcp`,
      FLUX_CLOUD_LOGIN_REQUIRED: process.env.FLUX_CLOUD_LOGIN_REQUIRED ?? "1",
      FLUX_CLOUD_RETURN_URL: `${server!.origin}/`,
      NO_PROXY: "127.0.0.1,localhost", no_proxy: "127.0.0.1,localhost",
    };
    if (quitting) return;
    backend = new BackendHost({ command, args: app.isPackaged ? ["--port", String(port)] : [join(repoRoot, "backend/desktop_entry.py"), "--port", String(port)], cwd: app.isPackaged ? dataDir : join(repoRoot, "backend"), env, origin: backendOrigin, dataDir });
    backend.on("state", (next: DesktopState) => broadcast(next));
    await backend.start();
    startDesktopHost();
    if (mainWindow && !mainWindow.isDestroyed() && new URL(mainWindow.webContents.getURL()).pathname === "/_desktop/start") {
      await mainWindow.loadURL(`${server!.origin}/solo`);
    }
  } catch (error) {
    broadcast({ ...state, phase: "failed", message: error instanceof Error ? error.message : String(error) });
  } finally { restarting = false; }
}

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => {
    if (mainWindow) { if (mainWindow.isMinimized()) mainWindow.restore(); mainWindow.focus(); }
    else void createWindow().catch(showError);
  });
  app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); });
  app.on("activate", () => { if (BrowserWindow.getAllWindows().length === 0) void createWindow().catch(showError); });
  app.on("before-quit", (event) => {
    if (closed) return;
    event.preventDefault();
    if (quitting) return;
    quitting = true;
    void (async () => {
      await stopDesktopHost();
      await embeddedIde?.close();
      await backend?.stop();
      await server?.close();
      await saveQueue.catch(() => undefined);
      closed = true;
      app.quit();
    })().catch(() => { closed = true; app.quit(); });
  });
  void app.whenReady().then(async () => {
    await mkdir(desktopDir, { recursive: true });
    prefs = await loadPreferences(prefsFile);
    backendOrigin = `http://127.0.0.1:${await unusedPort()}`;
    server = new WorkbenchServer({
      backendOrigin, preferredPort: prefs.port,
      rendererDir: app.isPackaged ? join(process.resourcesPath, "renderer") : join(repoRoot, "apps/web-dashboard/dist"),
      resourcesDir: join(here, "../resources"),
      onLogin: (code) => {
        if (mainWindow && server) {
          const target = new URL(mainWindow.webContents.getURL() || `${server.origin}/solo`);
          target.searchParams.set("code", code);
          void mainWindow.loadURL(target.toString());
          mainWindow.show(); mainWindow.focus();
        }
      },
    });
    await server.start();
    prefs.port = Number(new URL(server.origin).port);
    void persist().catch(() => undefined);
    installIpc(); menu();
    await Promise.all([createWindow(), restartBackend()]);
  }).catch((error) => { showError(error); app.quit(); });
}
