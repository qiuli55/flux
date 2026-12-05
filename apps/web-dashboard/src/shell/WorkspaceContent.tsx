import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import type { View } from "../app/router";
import { useDesktopWorkspace } from "../app/DesktopWorkspace";
import { OverviewPage } from "../pages/OverviewPage";
import { Button } from "./ui";

const SoloPage = lazy(() =>
  import("../pages/SoloPage").then((m) => ({ default: m.SoloPage })),
);
const IdePage = lazy(() =>
  import("../pages/IdePage").then((m) => ({ default: m.IdePage })),
);
const TasksPage = lazy(() =>
  import("../pages/TasksPage").then((m) => ({ default: m.TasksPage })),
);
const AssistantPage = lazy(() =>
  import("../pages/AssistantPage").then((m) => ({ default: m.AssistantPage })),
);
const SkillsPage = lazy(() =>
  import("../pages/SkillsPage").then((m) => ({ default: m.SkillsPage })),
);
const ArtifactsPage = lazy(() =>
  import("../pages/ArtifactsPage").then((m) => ({ default: m.ArtifactsPage })),
);
const AutomationsPage = lazy(() =>
  import("../pages/AutomationsPage").then((m) => ({ default: m.AutomationsPage })),
);
const FileLibraryPage = lazy(() =>
  import("../pages/FileLibraryPage").then((m) => ({ default: m.FileLibraryPage })),
);
const BillingPage = lazy(() =>
  import("../pages/BillingPage").then((m) => ({ default: m.BillingPage })),
);
const DiagnosticsPage = lazy(() =>
  import("../pages/DiagnosticsPage").then((m) => ({
    default: m.DiagnosticsPage,
  })),
);
const SettingsPage = lazy(() =>
  import("../pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);

class PageBoundary extends Component<
  { children: ReactNode },
  { error: boolean }
> {
  state = { error: false };
  static getDerivedStateFromError() {
    return { error: true };
  }
  render() {
    return this.state.error ? (
      <div className="flx-load-state" role="alert">
        <h2>页面暂时无法打开</h2>
        <p>请刷新后重试。已保存的任务与项目不受影响。</p>
        <Button onClick={() => window.location.reload()}>刷新页面</Button>
      </div>
    ) : (
      this.props.children
    );
  }
}
export function WorkspaceContent({
  view,
  navigate,
}: {
  view: View;
  navigate: (v: View) => void;
}) {
  const desktop = Boolean(useDesktopWorkspace());
  const [visitedSolo, setVisitedSolo] = useState(view === "solo");
  const [visitedIde, setVisitedIde] = useState(view === "ide");
  useEffect(() => {
    if (!desktop) return;
    if (view === "solo") setVisitedSolo(true);
    if (view === "ide") setVisitedIde(true);
  }, [desktop, view]);

  const renderMode = (mode: "solo" | "ide") => (
    <WorkspacePage key={mode} embedded hidden={view !== mode}>
      {mode === "solo" ? (
        <SoloPage active={view === mode} navigate={navigate} onOpenWorkspace={() => navigate("ide")} />
      ) : (
        <IdePage active={view === mode} navigate={navigate} onBackToSolo={() => navigate("solo")} />
      )}
    </WorkspacePage>
  );
  const embedded = view === "solo" || view === "ide";
  return (
    <>
      {(view === "solo" || (desktop && visitedSolo)) && renderMode("solo")}
      {(view === "ide" || (desktop && visitedIde)) && renderMode("ide")}
      {!embedded && (
        <WorkspacePage key={view}>
          {view === "overview" ? <OverviewPage navigate={navigate} /> : null}
          {view === "tasks" ? <TasksPage navigate={navigate} /> : null}
          {view === "assistant" ? <AssistantPage /> : null}
          {view === "artifacts" ? <ArtifactsPage /> : null}
          {view === "automations" ? <AutomationsPage /> : null}
          {view === "library" ? <FileLibraryPage /> : null}
          {view === "skills" ? <SkillsPage /> : null}
          {view === "billing" ? <BillingPage /> : null}
          {view === "diagnostics" ? <DiagnosticsPage /> : null}
          {view === "settings" ? <SettingsPage /> : null}
        </WorkspacePage>
      )}
    </>
  );
}

function LoadingPage() {
  const [delayed, setDelayed] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setDelayed(true), 15_000);
    return () => window.clearTimeout(timer);
  }, []);
  if (delayed) return (
    <div className="flx-load-state" role="status">
      <p>页面加载时间较长</p>
      <Button onClick={() => window.location.reload()}>重新加载工作台</Button>
    </div>
  );
  return <div className="flx-load-state" role="status" aria-label="Flux" aria-busy="true">
    <span className="flx-loading-mark" />
  </div>;
}

function WorkspacePage({ embedded = false, hidden = false, children }: {
  embedded?: boolean;
  hidden?: boolean;
  children: ReactNode;
}) {
  const page = (
    <PageBoundary>
      <Suspense fallback={<LoadingPage />}>
        <div
          className={`fx-view-enter ${embedded ? "fx-embed" : ""}`}
        >
          {children}
        </div>
      </Suspense>
    </PageBoundary>
  );
  return embedded ? <div className="fx-mode-page" hidden={hidden}>{page}</div> : page;
}
