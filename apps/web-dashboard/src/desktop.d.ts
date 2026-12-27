import type {
  BrowserViewRect,
  DesktopAgentBrowserState,
  DesktopBrowserState,
  DesktopShareRequest,
  DesktopShareResult,
  DesktopShareSourceList,
} from "./desktop/types";

interface FluxDesktopState {
  phase: "starting" | "ready" | "failed" | "stopped";
  message: string;
  logs: string[];
  dataDir: string;
}

export interface FluxDesktopUserBrowser {
  setBounds: (rect: BrowserViewRect | null) => void;
  navigate: (input: string) => Promise<{ ok: boolean; url?: string; message?: string }>;
  action: (action: "back" | "forward" | "reload" | "home") => Promise<void>;
  onState: (callback: (state: DesktopBrowserState) => void) => () => void;
}

export interface FluxDesktopAgentBrowser {
  setBounds: (rect: BrowserViewRect | null) => void;
  onState: (callback: (state: DesktopAgentBrowserState) => void) => () => void;
}

export interface FluxDesktopSharing {
  onRequest: (callback: (request: DesktopShareRequest) => void) => () => void;
  respond: (result: DesktopShareResult) => Promise<void>;
  onSourceRequest: (callback: (payload: DesktopShareSourceList) => void) => () => void;
  selectSource: (id: string) => Promise<boolean>;
  end: () => Promise<void>;
  /** 后端 / 开关要求立即结束分享时触发，渲染进程必须停止本机媒体轨。 */
  onEnded: (callback: () => void) => () => void;
}

export interface FluxDesktopBridge {
  readonly isDesktop: boolean;
  readonly platform: string;
  showAppMenu: (menu: "file" | "edit" | "view" | "help", position: { x: number; y: number }) => Promise<void>;
  setChromeTheme: (theme: "light" | "dark") => Promise<void>;
  chooseWorkspaceRoot: () => Promise<string | null>;
  /** 文件库「在文件夹中显示」（仅桌面端）。 */
  showItemInFolder?: (path: string) => Promise<void>;
  openNativeIde?: (request: { projectId?: string | null; taskId?: string | null; changeId?: string }) => Promise<void>;
  embeddedIdeAvailable?: () => Promise<boolean>;
  showEmbeddedIde?: (request: { projectId?: string | null; taskId?: string | null; changeId?: string }, bounds: { x: number; y: number; width: number; height: number }) => Promise<void>;
  layoutEmbeddedIde?: (bounds: { x: number; y: number; width: number; height: number }) => Promise<void>;
  hideEmbeddedIde?: () => Promise<void>;
  onWorkspaceChanged: (callback: (root: string) => void) => () => void;
  getState: () => Promise<FluxDesktopState>;
  restartBackend: () => Promise<void>;
  beginLogin: (provider?: "github" | "google") => Promise<void>;
  /** Public device ID for account-cloud permits. The device token stays in Electron. */
  getBuiltinDevice?: () => Promise<{ deviceId: string }>;
  onStateChanged: (callback: (state: FluxDesktopState) => void) => () => void;
  /** 用户自己使用的内置浏览器（真实 WebContentsView）。 */
  userBrowser?: FluxDesktopUserBrowser;
  /** Agent 独立浏览器会话（与用户浏览器分开）。 */
  agentBrowser?: FluxDesktopAgentBrowser;
  /** 桌面分享：Agent 请求时弹中文说明并走系统选择器。 */
  sharing?: FluxDesktopSharing;
  /** Agent 浏览器会话活动状态（用于自动切到「Agent 浏览器」页）。 */
  onAgentBrowser?: (callback: (state: DesktopAgentBrowserState) => void) => () => void;
}

declare global {
  interface Window {
    fluxDesktop?: FluxDesktopBridge;
  }
}

export {};
