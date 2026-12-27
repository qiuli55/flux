import { contextBridge, ipcRenderer } from "electron";
import type { DesktopState, NativeIdeRequest } from "./contracts.js";

interface BrowserRect { x: number; y: number; width: number; height: number }
interface BrowserState {
  url: string;
  title: string;
  can_go_back: boolean;
  can_go_forward: boolean;
  loading: boolean;
}
interface AgentBrowserState extends BrowserState { active: boolean; session_key: string }
interface ShareRequest { request_id: string; session_key: string }
interface ShareSource { id: string; name: string; kind: "window" | "screen"; thumbnail?: string }
interface ShareSourceList {
  sources: ShareSource[];
  /** 当前环境是否能可靠分享单个窗口；false 时列表里只有屏幕源。 */
  window_supported: boolean;
  /** 不支持窗口分享时的中文说明。 */
  note?: string;
}
interface ShareResult {
  granted: boolean;
  message?: string;
  source_id?: string;
  kind?: "window" | "screen" | "region";
  width?: number;
  height?: number;
  label?: string;
}

const subscribe = <T,>(channel: string, callback: (value: T) => void): (() => void) => {
  const listener = (_event: Electron.IpcRendererEvent, value: T) => callback(value);
  ipcRenderer.on(channel, listener);
  return () => ipcRenderer.removeListener(channel, listener);
};

const userBrowser = Object.freeze({
  setBounds: (rect: BrowserRect | null): void => ipcRenderer.send("desktop:user-browser-bounds", rect),
  navigate: (input: string): Promise<{ ok: boolean; url?: string; message?: string }> =>
    ipcRenderer.invoke("desktop:user-browser-navigate", input),
  action: (action: "back" | "forward" | "reload" | "home"): Promise<void> =>
    ipcRenderer.invoke("desktop:user-browser-action", action),
  onState: (callback: (state: BrowserState) => void): (() => void) =>
    subscribe("desktop:user-browser-state", callback),
});

const agentBrowser = Object.freeze({
  setBounds: (rect: BrowserRect | null): void => ipcRenderer.send("desktop:agent-browser-bounds", rect),
  onState: (callback: (state: AgentBrowserState) => void): (() => void) =>
    subscribe("desktop:agent-browser", callback),
});

const sharing = Object.freeze({
  onRequest: (callback: (request: ShareRequest) => void): (() => void) =>
    subscribe("desktop:share-requested", callback),
  respond: (result: ShareResult): Promise<void> =>
    ipcRenderer.invoke("desktop:share-result", result),
  onSourceRequest: (callback: (payload: ShareSourceList) => void): (() => void) =>
    subscribe("desktop:share-source-request", callback),
  selectSource: (id: string): Promise<boolean> =>
    ipcRenderer.invoke("desktop:share-source-selected", id),
  end: (): Promise<void> => ipcRenderer.invoke("desktop:share-end"),
  onEnded: (callback: () => void): (() => void) => {
    const listener = () => callback();
    ipcRenderer.on("desktop:share-ended", listener);
    return () => ipcRenderer.removeListener("desktop:share-ended", listener);
  },
});

contextBridge.exposeInMainWorld("fluxDesktop", Object.freeze({
  isDesktop: true,
  platform: process.platform,
  showAppMenu: (menu: "file" | "edit" | "view" | "help", position: { x: number; y: number }): Promise<void> => ipcRenderer.invoke("desktop:show-menu", menu, position),
  setChromeTheme: (theme: "light" | "dark"): Promise<void> => ipcRenderer.invoke("desktop:chrome-theme", theme),
  getState: (): Promise<DesktopState> => ipcRenderer.invoke("desktop:state"),
  restartBackend: (): Promise<void> => ipcRenderer.invoke("desktop:restart"),
  beginLogin: (provider?: "github" | "google"): Promise<void> => ipcRenderer.invoke("desktop:login", provider),
  getBuiltinDevice: (): Promise<{ deviceId: string }> => ipcRenderer.invoke("desktop:builtin-device"),
  chooseWorkspaceRoot: (): Promise<string | null> => ipcRenderer.invoke("desktop:choose-workspace"),
  showItemInFolder: (path: string): Promise<void> => ipcRenderer.invoke("desktop:show-item-in-folder", path),
  openNativeIde: (request: NativeIdeRequest): Promise<void> => ipcRenderer.invoke("desktop:open-native-ide", request),
  embeddedIdeAvailable: (): Promise<boolean> => ipcRenderer.invoke("desktop:embedded-ide-available"),
  showEmbeddedIde: (request: NativeIdeRequest, bounds: Electron.Rectangle): Promise<void> => ipcRenderer.invoke("desktop:embedded-ide-show", request, bounds),
  layoutEmbeddedIde: (bounds: Electron.Rectangle): Promise<void> => ipcRenderer.invoke("desktop:embedded-ide-layout", bounds),
  hideEmbeddedIde: (): Promise<void> => ipcRenderer.invoke("desktop:embedded-ide-hide"),
  onWorkspaceChanged: (callback: (root: string) => void) => subscribe("desktop:workspace-changed", callback),
  onStateChanged: (callback: (state: DesktopState) => void) => subscribe("desktop:state-changed", callback),
  userBrowser,
  agentBrowser,
  sharing,
  onAgentBrowser: (callback: (state: AgentBrowserState) => void): (() => void) =>
    subscribe("desktop:agent-browser", callback),
}));
