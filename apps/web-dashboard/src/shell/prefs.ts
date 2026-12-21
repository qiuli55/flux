/**
 * 本地界面偏好：侧栏宽度、状态栏显隐、减少动效。
 * 用 useSyncExternalStore 做极简外部 store，保证设置页改动即时反映到外壳（同一进程内同步）。
 * 持久化在 localStorage（键 flux.fx.prefs）；减少动效同时开关 html 上的 fx-reduce-motion 类。
 */
import { useSyncExternalStore } from "react";

import { isPermissionMode, type PermissionMode, type RunningMessageStrategy } from "../api/types";

export interface Prefs {
  wide: boolean;
  statusbar: boolean;
  reduceMotion: boolean;
  theme: "light" | "dark";
  /** 新建对话 / 任务采用的默认权限模式；可在单次对话输入栏临时覆盖 */
  permissionMode: PermissionMode;
  /** 执行中收到新消息时的账号级策略；本地仅作离线缓存。 */
  runningMessageStrategy: RunningMessageStrategy;
}

const KEY = "flux.fx.prefs";
const DEFAULTS: Prefs = {
  wide: true,
  statusbar: true,
  reduceMotion: false,
  theme: "light",
  permissionMode: "normal",
  runningMessageStrategy: "queue",
};

function read(): Prefs {
  try {
    const value = JSON.parse(
      localStorage.getItem(KEY) ?? "{}",
    ) as Partial<Prefs>;
    return {
      wide: typeof value.wide === "boolean" ? value.wide : DEFAULTS.wide,
      statusbar:
        typeof value.statusbar === "boolean"
          ? value.statusbar
          : DEFAULTS.statusbar,
      reduceMotion:
        typeof value.reduceMotion === "boolean"
          ? value.reduceMotion
          : DEFAULTS.reduceMotion,
      theme: value.theme === "dark" ? "dark" : "light",
      permissionMode: isPermissionMode(value.permissionMode)
        ? value.permissionMode
        : DEFAULTS.permissionMode,
      runningMessageStrategy: value.runningMessageStrategy === "soft_priority"
        ? "soft_priority"
        : DEFAULTS.runningMessageStrategy,
    };
  } catch {
    return { ...DEFAULTS };
  }
}

let state: Prefs = read();
const subs = new Set<() => void>();

function apply() {
  try {
    localStorage.setItem(KEY, JSON.stringify(state));
  } catch {
    /* Storage may be unavailable. */
  }
  document.documentElement.classList.toggle(
    "fx-reduce-motion",
    state.reduceMotion,
  );
  document.documentElement.dataset.theme = state.theme;
}

function emit() {
  apply();
  subs.forEach((fn) => fn());
}

/** 写入单项偏好并广播。 */
export function setPref<K extends keyof Prefs>(key: K, value: Prefs[K]): void {
  state = { ...state, [key]: value };
  emit();
}

export function resetPrefs(): void {
  state = { ...DEFAULTS };
  emit();
}

function subscribe(fn: () => void): () => void {
  subs.add(fn);
  return () => {
    subs.delete(fn);
  };
}

/** 订阅全部偏好。 */
export function usePrefs(): Prefs {
  return useSyncExternalStore(subscribe, () => state);
}

/** 在模块加载时应用一次（减少动效类），避免首帧闪烁。 */
apply();
