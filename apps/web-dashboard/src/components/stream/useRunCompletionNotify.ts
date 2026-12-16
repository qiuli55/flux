import { useEffect, useRef } from "react";

import type { StreamSnapshot } from "./streamModel";

/**
 * 本轮执行结束时若页面在后台，发一条系统通知（TRAE / Copilot 的任务状态通知）。
 * 权限在用户发起执行的手势链里申请一次；未授权则静默跳过。
 */
export function useRunCompletionNotify(snapshot: StreamSnapshot | undefined, title: string) {
  const prevLive = useRef(false);
  const live = Boolean(snapshot?.live);
  useEffect(() => {
    if (typeof Notification === "undefined") {
      prevLive.current = live;
      return;
    }
    if (live && !prevLive.current && Notification.permission === "default") {
      void Notification.requestPermission().catch(() => undefined);
    }
    if (!live && prevLive.current && snapshot && document.hidden && Notification.permission === "granted") {
      const state = snapshot.stopped ? "已停止" : snapshot.error ? "执行中断" : "执行完成";
      new Notification(`Flux · ${state}`, { body: title, tag: "flux-run-done" });
    }
    prevLive.current = live;
  }, [live, snapshot, title]);
}
