import { useEffect, useRef, useState } from "react";

export function EmbeddedIdeSurface({ projectId, taskId, changeId }: {
  projectId: string | null;
  taskId: string | null;
  changeId: string | null;
}) {
  const surface = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const element = surface.current;
    const desktop = window.fluxDesktop;
    if (!element || !desktop?.showEmbeddedIde) return;
    let active = true;
    let shown = false;
    let request = 0;
    const bounds = () => {
      const { x, y, width, height } = element.getBoundingClientRect();
      return { x, y, width, height };
    };
    const updateVisibility = () => {
      const blocked = Boolean(document.querySelector(".fx-overlay, .flux-workspace-menu, .flx-pop-menu"));
      if (blocked) {
        if (shown) {
          shown = false;
          request++;
          void desktop.hideEmbeddedIde?.().catch(() => undefined);
        }
      } else if (!shown && !error) {
        shown = true;
        const start = ++request;
        void desktop.showEmbeddedIde!({ projectId, taskId, changeId: changeId ?? undefined }, bounds()).then(() => {
          if (active && start === request) void desktop.layoutEmbeddedIde?.(bounds()).catch(() => undefined);
        }).catch((reason: unknown) => {
          if (active && start === request) setError(reason instanceof Error ? reason.message.replace(/^Error invoking remote method .*?: Error: /, "") : "无法打开同窗工作台");
        });
      }
    };
    const layout = () => { if (shown) void desktop.layoutEmbeddedIde?.(bounds()).catch(() => undefined); };
    const resize = new ResizeObserver(layout);
    resize.observe(element);
    const overlay = new MutationObserver(updateVisibility);
    overlay.observe(document.body, { childList: true, subtree: true });
    updateVisibility();
    const stopWorkspace = desktop.onWorkspaceChanged(() => setAttempt((current) => current + 1));
    return () => {
      active = false;
      resize.disconnect();
      overlay.disconnect();
      stopWorkspace?.();
      void desktop.hideEmbeddedIde?.().catch(() => undefined);
    };
  }, [projectId, taskId, changeId, attempt, error]);

  return (
    <div ref={surface} className="ide-embedded-surface">
      {error ? (
        <div role="alert">
          <p>{error}</p>
          <button type="button" className="btn btn-ghost" onClick={() => { setError(""); setAttempt((current) => current + 1); }}>重试</button>
        </div>
      ) : <p role="status">正在连接 Code - OSS 工作台…</p>}
    </div>
  );
}
