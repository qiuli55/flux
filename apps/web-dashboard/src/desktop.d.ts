interface FluxDesktopState {
  phase: "starting" | "ready" | "failed" | "stopped";
  message: string;
  logs: string[];
  dataDir: string;
}

export interface FluxDesktopBridge {
  readonly isDesktop: boolean;
  readonly platform: string;
  showAppMenu: (menu: "file" | "edit" | "view" | "help", position: { x: number; y: number }) => Promise<void>;
  setChromeTheme: (theme: "light" | "dark") => Promise<void>;
  chooseWorkspaceRoot: () => Promise<string | null>;
  /** 文件库「在文件夹中显示」（仅桌面端）。 */
  showItemInFolder?: (path: string) => Promise<void>;
  onWorkspaceChanged: (callback: (root: string) => void) => () => void;
  getState: () => Promise<FluxDesktopState>;
  restartBackend: () => Promise<void>;
  beginLogin: () => Promise<void>;
  onStateChanged: (callback: (state: FluxDesktopState) => void) => () => void;
}

declare global {
  interface Window {
    fluxDesktop?: FluxDesktopBridge;
  }
}

export {};
