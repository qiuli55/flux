/**
 * Flux · 视图壳。
 *
 * 全局外壳（fx 设计系统）承载 7 个视图：
 * - /overview  概览
 * - /tasks     任务看板（只读分组）
 * - /solo      Solo 任务执行中心（需求澄清 → 计划 → 执行 → 审核）
 * - /ide       IDE 工作台（真实文件树 / 编辑器 / 变更 / Git / Agent / 用户终端）
 * - /skills    能力（Agent 档案 / Skill / Connector）查看与导入
 * - /diagnostics 系统诊断
 * - /settings  设置
 *
 * 命令面板（⌘K）与全局提示在壳层挂载，跨视图命令通过 IDE 意图队列传递。
 */
import { lazy, Suspense, useEffect, type ComponentType } from "react";
import { AuthGate } from "./app/AuthGate";
import { DesktopStatus } from "./desktop/DesktopStatus";
import { DesktopChrome } from "./desktop/DesktopChrome";
import { DesktopShareDialog } from "./desktop/DesktopShareDialog";
import { StartupGate } from "./desktop/StartupGate";
import { StartupScreen } from "./desktop/StartupScreen";

let preparedWorkbench: ComponentType | null = null;
const loadWorkbench = () => import("./app/Workbench").then((module) => {
  preparedWorkbench = module.default;
  return module;
});
const Workbench = lazy(loadWorkbench);

function WorkspaceEntry() {
  // A desktop-prefetched module can render synchronously. Passing it through a
  // fresh lazy boundary again would incur React's fallback reveal delay.
  const Content = preparedWorkbench ?? Workbench;
  return <Suspense fallback={<StartupScreen />}><Content /></Suspense>;
}

export default function App() {
  const desktopBridge = window.fluxDesktop;
  useEffect(() => {
    // Prepare code while Python starts, but never mount API consumers before ready.
    // Web keeps the login-only entry lightweight.
    if (window.fluxDesktop) void loadWorkbench().catch(() => undefined);
  }, []);
  return (
    <>
      <DesktopChrome />
      {desktopBridge?.sharing ? <DesktopShareDialog bridge={desktopBridge} /> : null}
      <StartupGate>
        <DesktopStatus />
        <AuthGate>
          <WorkspaceEntry />
        </AuthGate>
      </StartupGate>
    </>
  );
}
