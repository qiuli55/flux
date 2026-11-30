import { useEffect, useState } from "react";
import "./desktop.css";

export function DesktopStatus() {
  const bridge = window.fluxDesktop;
  const [state, setState] = useState<Awaited<ReturnType<NonNullable<Window["fluxDesktop"]>["getState"]>> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!bridge) return;
    let alive = true;
    const update = (next: Awaited<ReturnType<NonNullable<Window["fluxDesktop"]>["getState"]>>) => { if (alive) setState(next); };
    const unsubscribe = bridge.onStateChanged(update);
    void bridge.getState().then(update).catch(() => undefined);
    return () => { alive = false; unsubscribe(); };
  }, [bridge]);
  if (!bridge || !state || state.phase === "ready") return null;
  return (
    <aside className="flux-desktop-status" role="status" aria-live="polite">
      <span>{error || state.message}</span>
      <button disabled={state.phase === "starting"} onClick={() => {
        setError("");
        void bridge.restartBackend().catch((reason: unknown) => setError(String(reason)));
      }}>{state.phase === "starting" ? "正在连接…" : "重新连接"}</button>
      {state.logs.length > 0 ? <details><summary>服务日志</summary><pre>{state.logs.join("\n")}</pre></details> : null}
    </aside>
  );
}
