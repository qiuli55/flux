import { useEffect, useState, type ReactNode } from "react";
import { StartupScreen } from "./StartupScreen";

type State = Awaited<ReturnType<NonNullable<Window["fluxDesktop"]>["getState"]>>;

export function StartupGate({ children }: { children: ReactNode }) {
  const bridge = window.fluxDesktop;
  const [state, setState] = useState<State | null>(null);
  const [connected, setConnected] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState("");
  useEffect(() => {
    if (!bridge) return;
    let alive = true;
    let receivedEvent = false;
    const update = (next: State) => {
      if (!alive) return;
      setState(next);
      if (next.phase === "ready") setConnected(true);
    };
    const unsubscribe = bridge.onStateChanged((next) => { receivedEvent = true; update(next); });
    void bridge.getState().then((next) => { if (!receivedEvent) update(next); }).catch((error: unknown) => {
      if (!receivedEvent) update({ phase: "failed", message: error instanceof Error ? error.message : String(error), logs: [], dataDir: "" });
    });
    return () => { alive = false; unsubscribe(); };
  }, [bridge]);
  // A later service failure is handled by DesktopStatus without discarding user input.
  if (!bridge || connected) return <>{children}</>;
  const failure = state?.phase === "failed" || state?.phase === "stopped" ? { ...state, message: retryError || state.message } : undefined;
  return <StartupScreen failure={failure} retrying={retrying} onRetry={() => {
    if (retrying) return;
    setRetrying(true); setRetryError("");
    void bridge.restartBackend().catch((error: unknown) => setRetryError(error instanceof Error ? error.message : String(error))).finally(() => setRetrying(false));
  }} />;
}
