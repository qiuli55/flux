import type { BrowserWindowConstructorOptions } from "electron";

export function chromeTheme(theme: unknown): { color: string; symbolColor: string; height: number } {
  if (theme !== "light" && theme !== "dark") throw new Error("无效的窗口主题");
  return { color: theme === "dark" ? "#1e1d1b" : "#edeae3", symbolColor: theme === "dark" ? "#c6bfb3" : "#57524b", height: 40 };
}

/** Native caption buttons preserve snapping, resize and system accessibility. */
export function windowChrome(platform: NodeJS.Platform): BrowserWindowConstructorOptions {
  return platform === "darwin" ? {} : { titleBarStyle: "hidden", titleBarOverlay: chromeTheme("light") };
}

const menuIds = new Set(["file", "edit", "view", "help"]);
export function menuRequest(id: unknown, point: unknown, width: number, height: number): { id: string; x: number; y: number } {
  if (typeof id !== "string" || !menuIds.has(id)) throw new Error("无效的应用菜单");
  if (!point || typeof point !== "object" || !("x" in point) || !("y" in point) ||
    typeof point.x !== "number" || typeof point.y !== "number" || !Number.isFinite(point.x) || !Number.isFinite(point.y)) throw new Error("无效的菜单位置");
  return { id, x: Math.max(0, Math.min(width, Math.round(point.x))), y: Math.max(0, Math.min(height, Math.round(point.y))) };
}
