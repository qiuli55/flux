import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { platform } from "../../app/platform";
import { Icon } from "../../shell/Icon";
import "./workspace-picker.css";

export function WorkspacePicker() {
  const [root, setRoot] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const desktop = platform.desktop;
  const trigger = useRef<HTMLButtonElement>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        trigger.current?.focus();
      }
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  useEffect(() => {
    let alive = true;
    api
      .getWorkspaceRoot()
      .then((payload) => {
        if (alive) setRoot(payload.root);
      })
      .catch(() => {
        if (alive) setError("无法读取工作目录，请重新打开页面重试。");
      });
    const unsubscribe = desktop?.onWorkspaceChanged?.((nextRoot) =>
      setRoot(nextRoot),
    );
    return () => {
      alive = false;
      unsubscribe?.();
    };
  }, [desktop]);

  const choose = async () => {
    if (!desktop?.chooseWorkspaceRoot) {
      setOpen(false);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const nextRoot = await desktop.chooseWorkspaceRoot();
      if (nextRoot) setRoot(nextRoot);
      setOpen(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法打开工作目录");
    } finally {
      setBusy(false);
    }
  };

  const name = root
    ? (root.split(/[\\/]/).filter(Boolean).at(-1) ?? root)
    : "Workspace";

  return (
    <div className="flux-workspace-picker">
      <button
        type="button"
        ref={trigger}
        className="flux-workspace-trigger"
        onClick={() => setOpen((value) => !value)}
        title={root || "选择工作目录"}
        aria-expanded={open}
      >
        <Icon name="folder" />
        <span className="flux-workspace-name">{name}</span>
        <span className="flux-workspace-chevron">⌄</span>
      </button>

      {open ? (
        <>
          <button
            type="button"
            className="flux-workspace-backdrop"
            aria-label="关闭工作目录菜单"
            onClick={() => setOpen(false)}
          />
          <div className="flux-workspace-menu">
            <div className="flux-workspace-menu-label">WORKSPACE</div>
            <div className="flux-workspace-current" title={root || undefined}>
              {root || "尚未选择工作目录"}
            </div>
            {error ? (
              <p role="alert" className="flux-workspace-hint">
                {error}
              </p>
            ) : null}
            <button
              type="button"
              className="flux-workspace-open"
              onClick={() => void choose()}
              disabled={busy || !desktop}
            >
              <span>▣</span>
              {busy ? "正在打开…" : "打开本地文件夹…"}
            </button>
            {!desktop ? (
              <div className="flux-workspace-hint">
                本地目录选择需要使用 Flux 桌面版
              </div>
            ) : null}
          </div>
        </>
      ) : null}
    </div>
  );
}
