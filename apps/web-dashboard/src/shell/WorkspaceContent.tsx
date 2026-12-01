import { Component, lazy, Suspense, type ReactNode } from "react";
import type { View } from "../app/router";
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
  return (
    <PageBoundary key={view}>
      <Suspense
        fallback={
          <div className="flx-load-state" role="status" aria-label="Flux" aria-busy="true">
            <span className="flx-loading-mark" />
          </div>
        }
      >
        <div
          className={`fx-view-enter ${view === "solo" || view === "ide" ? "fx-embed" : ""}`}
        >
          {view === "overview" ? <OverviewPage navigate={navigate} /> : null}
          {view === "tasks" ? <TasksPage navigate={navigate} /> : null}
          {view === "solo" ? (
            <SoloPage onOpenWorkspace={() => navigate("ide")} />
          ) : null}
          {view === "ide" ? (
            <IdePage onBackToSolo={() => navigate("solo")} />
          ) : null}
          {view === "assistant" ? <AssistantPage /> : null}
          {view === "artifacts" ? <ArtifactsPage /> : null}
          {view === "automations" ? <AutomationsPage /> : null}
          {view === "library" ? <FileLibraryPage /> : null}
          {view === "skills" ? <SkillsPage /> : null}
          {view === "billing" ? <BillingPage /> : null}
          {view === "diagnostics" ? <DiagnosticsPage /> : null}
          {view === "settings" ? <SettingsPage /> : null}
        </div>
      </Suspense>
    </PageBoundary>
  );
}
