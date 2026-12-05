/**
 * 桌面分享说明与系统选择器入口（R8）。
 *
 * Agent 通过桌面命令请求「操作桌面」时，这里先向用户说明，再由用户主动触发
 * navigator.mediaDevices.getDisplayMedia：Windows / macOS 上由 Electron
 * 交给系统选择器；没有系统选择器的平台由主进程列出窗口 / 屏幕，用户明确选择后
 * 才分享。不会默认分享整个桌面。
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { Modal } from "../shell/Overlay";
import type {
  DesktopShareRequest,
  DesktopShareResult,
  DesktopShareSourceList,
} from "./types";

type DesktopBridge = NonNullable<Window["fluxDesktop"]>;

export function DesktopShareDialog({ bridge }: { bridge: DesktopBridge }) {
  const sharing = bridge.sharing;
  const [request, setRequest] = useState<DesktopShareRequest | null>(null);
  const [sourceList, setSourceList] = useState<DesktopShareSourceList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const streamRef = useRef<MediaStream | null>(null);
  const settled = useRef(false);
  const selectedSource = useRef("");

  useEffect(() => {
    if (!sharing) return;
    return sharing.onRequest((next) => {
      settled.current = false;
      selectedSource.current = "";
      setRequest(next);
      setSourceList(null);
      setError(null);
    });
  }, [sharing]);

  useEffect(() => {
    if (!sharing) return;
    return sharing.onSourceRequest((list) => setSourceList(list));
  }, [sharing]);

  // 关闭「操作桌面」/ 结束分享时，主进程会广播；必须立即停掉本机媒体轨。
  useEffect(() => {
    if (!sharing) return;
    return sharing.onEnded(() => {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      settled.current = true;
      setRequest(null);
      setSourceList(null);
      setBusy(false);
    });
  }, [sharing]);

  const settle = useCallback(
    async (result: DesktopShareResult) => {
      if (settled.current) return;
      settled.current = true;
      try {
        await sharing?.respond(result);
      } finally {
        setRequest(null);
        setSourceList(null);
        setBusy(false);
      }
    },
    [sharing],
  );

  const start = useCallback(async () => {
    if (!request || !sharing) return;
    const media = navigator.mediaDevices;
    if (!media?.getDisplayMedia) {
      setError("当前环境不支持系统屏幕分享，请在桌面端操作。");
      await settle({ granted: false, message: "当前环境不支持系统屏幕分享。" });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const stream = await media.getDisplayMedia({ video: true, audio: false });
      streamRef.current = stream;
      const track = stream.getVideoTracks()[0];
      const settings = track?.getSettings() ?? {};
      const surface = settings.displaySurface;
      const kind = surface === "window" || surface === "browser" ? "window" : "screen";
      track?.addEventListener("ended", () => {
        streamRef.current = null;
        void sharing.end();
      });
      await settle({
        granted: true,
        kind,
        width: settings.width,
        height: settings.height,
        label: track?.label ?? "",
        source_id: selectedSource.current || undefined,
      });
    } catch {
      setError("你取消了分享，Agent 不能操作未分享的桌面范围。");
      await settle({
        granted: false,
        message: "你取消了分享，Agent 不能操作未分享的桌面范围。",
      });
    }
  }, [request, sharing, settle]);

  const cancel = useCallback(async () => {
    if (sourceList) {
      // 让主进程拒绝挂起的 getDisplayMedia。
      await sharing?.selectSource("");
    }
    await settle({ granted: false, message: "你取消了分享，Agent 不能操作桌面。" });
  }, [sourceList, sharing, settle]);

  if (!request) return null;
  const sources = sourceList?.sources ?? null;
  // 能力在最初的请求里就已知：系统选择器 / 自定义列表出现之前，
  // 按钮和说明就必须改成「屏幕或区域」，不能先摆出会失败的「窗口」选项。
  const windowSupported = request.window_supported !== false;
  const note = request.note ?? sourceList?.note;

  return (
    <Modal
      open
      title="Agent 请求操作桌面"
      onClose={() => void cancel()}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={() => void cancel()}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || Boolean(sourceList)}
            onClick={() => void start()}
          >
            {busy ? "等待选择…" : windowSupported ? "选择窗口或屏幕" : "选择屏幕或区域"}
          </button>
        </>
      }
    >
      <p className="fx-d">
        {windowSupported
          ? "请选择一个窗口或一块屏幕分享给 Agent。Agent 只能操作你分享的范围，"
          : "请选择一块屏幕或区域分享给 Agent。Agent 只能操作你分享的范围，"}
        不会默认控制整个桌面。结束分享、关闭「操作桌面」或会话结束后会立即停止。
      </p>
      <p className="fx-d" role="note">
        macOS 当前仅支持点击和滚轮；键盘输入（type / key）会在确认分享范围时被拒绝。
        Windows / Linux 若只分享了小于目标窗口的区域，键盘输入会被拒绝（为安全起见）。
      </p>
      {!windowSupported && note ? (
        <p className="fx-d" role="note">
          {note}
        </p>
      ) : null}
      {sources ? (
        <div style={{ display: "grid", gap: 6, maxHeight: 240, overflow: "auto" }}>
          {sources.map((source) => (
            <button
              key={source.id}
              type="button"
              className="btn btn-ghost"
              onClick={() => {
                selectedSource.current = source.id;
                setSourceList(null);
                void sharing?.selectSource(source.id);
              }}
            >
              {source.kind === "screen" ? "屏幕" : "窗口"} · {source.name}
            </button>
          ))}
        </div>
      ) : null}
      {error ? (
        <div role="alert" className="fx-d" style={{ color: "var(--tn-danger)" }}>
          {error}
        </div>
      ) : null}
    </Modal>
  );
}
