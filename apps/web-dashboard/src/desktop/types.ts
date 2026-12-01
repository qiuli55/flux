/** 桌面桥的共享类型（preload 暴露的 window.fluxDesktop 的形状）。 */

export interface BrowserViewRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface DesktopBrowserState {
  url: string;
  title: string;
  can_go_back: boolean;
  can_go_forward: boolean;
  loading: boolean;
}

export interface DesktopAgentBrowserState extends DesktopBrowserState {
  active: boolean;
  session_key: string;
}

export interface DesktopShareRequest {
  request_id: string;
  session_key: string;
  /** 当前环境是否能可靠分享单个窗口；false 时界面只提供屏幕 / 区域。 */
  window_supported: boolean;
  /** 不支持窗口分享时的中文说明（在选择器出现前就展示）。 */
  note?: string;
}

export interface DesktopShareSource {
  id: string;
  name: string;
  kind: "window" | "screen";
  thumbnail?: string;
}

export interface DesktopShareSourceList {
  sources: DesktopShareSource[];
  /** 当前环境是否能可靠分享单个窗口；false 时列表里只有屏幕源。 */
  window_supported: boolean;
  /** 不支持窗口分享时的中文说明。 */
  note?: string;
}

export interface DesktopShareResult {
  granted: boolean;
  message?: string;
  source_id?: string;
  kind?: "window" | "screen" | "region";
  width?: number;
  height?: number;
  label?: string;
}

