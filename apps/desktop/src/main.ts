import { app, BrowserWindow, dialog, ipcMain, Menu, screen, shell, type IpcMainInvokeEvent } from "electron";
import { access, mkdir } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { BackendHost } from "./backend.js";
import { dataDirectory, findPython, loadPreferences, savePreferences } from "./config.js";
import type { DesktopPreferences, DesktopState } from "./contracts.js";
import { unusedPort, WorkbenchServer } from "./server.js";
import { chromeTheme, menuRequest, windowChrome } from "./chrome.js";
import { launchNativeIde, nativeIdeRequest } from "./nativeIde.js";
import { EmbeddedIde, embeddedBounds, findEmbeddedRuntime } from "./embeddedIde.js";
import type { NativeIdeRequest } from "./contracts.js";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, "../../..");
const dataDir = dataDirectory();
const desktopDir = join(dataDir, "desktop");
const prefsFile = join(desktopDir, "preferences.json");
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

function persist(): Promise<void> {
  const value = structuredClone(prefs);
  saveQueue = saveQueue.catch(() => undefined).then(() => savePreferences(prefsFile, value));
  return saveQueue;
}

function broadcast(next: DesktopState): void {
  state = next;
  for (const win of BrowserWindow.getAllWindows()) win.webContents.send("desktop:state-changed", state);
}

function trusted(event: IpcMainInvokeEvent): void {
  const frame = event.senderFrame;
  if (!server || !frame || frame !== event.sender.mainFrame || new URL(frame.url).origin !== server.origin) {
    throw new Error("桌面操作只能从 Flux 工作台发起");
  }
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

async function beginLogin(): Promise<void> {
  if (!server || state.phase !== "ready") throw new Error("本地服务尚未就绪");
  const response = await fetch(`${backendOrigin}/api/v1/cloud/session`, { signal: AbortSignal.timeout(20_000) });
  const payload = await response.json() as { data?: { login_url?: string } };
  if (!response.ok || !payload.data?.login_url) throw new Error("无法取得登录地址");
  const login = new URL(payload.data.login_url);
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
  ipcMain.handle("desktop:login", async (event) => { trusted(event); await beginLogin(); });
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
    if (mainWindow !== win) return;
    mainWindow = null;
    embeddedGeneration++;
    void embeddedIde?.close();
    embeddedIde = undefined;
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
    await backend?.stop();
    broadcast({ phase: "starting", message: "正在准备本地运行环境…", logs: [], dataDir });
    const port = Number(new URL(backendOrigin).port);
    const executable = join(process.resourcesPath, "backend", process.platform === "win32" ? "flux-backend.exe" : "flux-backend");
    const command = app.isPackaged ? executable : await findPython(repoRoot);
    if (app.isPackaged) await access(command);
    await mkdir(join(dataDir, "workspace"), { recursive: true });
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
      FLUX_KEY_VAULT_KEY_FILE: join(dataDir, "key-vault.key"),
      FLUX_MEMORY_PREFS_FILE: join(dataDir, "memory-prefs.json"),
      FLUX_COMPLETION_PREFS_FILE: join(dataDir, "completion-prefs.json"),
      FLUX_COMPLETION_STATS_FILE: join(dataDir, "completion-stats.json"),
      FLUX_DSH_HOME: join(dataDir, "dsh"), FLUX_DSH_WORKSPACE: join(dataDir, "dsh-workspace"),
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
