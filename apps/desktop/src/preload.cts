import { contextBridge, ipcRenderer } from "electron";
import type { DesktopState, NativeIdeRequest } from "./contracts.js";

const subscribe = <T,>(channel: string, callback: (value: T) => void): (() => void) => {
  const listener = (_event: Electron.IpcRendererEvent, value: T) => callback(value);
  ipcRenderer.on(channel, listener);
  return () => ipcRenderer.removeListener(channel, listener);
};

contextBridge.exposeInMainWorld("fluxDesktop", Object.freeze({
  isDesktop: true,
  platform: process.platform,
  showAppMenu: (menu: "file" | "edit" | "view" | "help", position: { x: number; y: number }): Promise<void> => ipcRenderer.invoke("desktop:show-menu", menu, position),
  setChromeTheme: (theme: "light" | "dark"): Promise<void> => ipcRenderer.invoke("desktop:chrome-theme", theme),
  getState: (): Promise<DesktopState> => ipcRenderer.invoke("desktop:state"),
  restartBackend: (): Promise<void> => ipcRenderer.invoke("desktop:restart"),
  beginLogin: (): Promise<void> => ipcRenderer.invoke("desktop:login"),
  chooseWorkspaceRoot: (): Promise<string | null> => ipcRenderer.invoke("desktop:choose-workspace"),
  openNativeIde: (request: NativeIdeRequest): Promise<void> => ipcRenderer.invoke("desktop:open-native-ide", request),
  embeddedIdeAvailable: (): Promise<boolean> => ipcRenderer.invoke("desktop:embedded-ide-available"),
  showEmbeddedIde: (request: NativeIdeRequest, bounds: Electron.Rectangle): Promise<void> => ipcRenderer.invoke("desktop:embedded-ide-show", request, bounds),
  layoutEmbeddedIde: (bounds: Electron.Rectangle): Promise<void> => ipcRenderer.invoke("desktop:embedded-ide-layout", bounds),
  hideEmbeddedIde: (): Promise<void> => ipcRenderer.invoke("desktop:embedded-ide-hide"),
  onWorkspaceChanged: (callback: (root: string) => void) => subscribe("desktop:workspace-changed", callback),
  onStateChanged: (callback: (state: DesktopState) => void) => subscribe("desktop:state-changed", callback),
}));
