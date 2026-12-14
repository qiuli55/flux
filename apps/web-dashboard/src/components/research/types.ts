/** Research run 的纯数据契约：组件只渲染 props，事件源由调用方注入。 */

export type ResearchRunStatus = "running" | "done" | "stopped";

export type ResearchTaskStatus = "running" | "done";

export type ResearchStepIcon =
  | "search"
  | "reviews"
  | "table"
  | "clock"
  | "tag"
  | "shield";

export interface ResearchStep {
  id: string;
  label: string;
  icon: ResearchStepIcon;
}

export interface ResearchTask {
  id: string;
  title: string;
  status: ResearchTaskStatus;
  /** 任务进行中逐步追加；完成后收起，展开时可见。 */
  steps?: ResearchStep[];
  /** 完成后收起成一行绿色结论。 */
  finding?: string;
  /** 右侧实时耗时；由事件源持续更新。 */
  elapsedMs?: number;
  /** 运行中在步骤末尾显示「旋转环 + 骨架条」占位。 */
  pending?: boolean;
}

export interface ResearchAnswer {
  lead: string;
  points: string[];
}

export interface ResearchMetrics {
  elapsedMs: number;
  sources: number;
  tokens: number;
}

export interface ResearchRunProps {
  question: string;
  tasks: ResearchTask[];
  status: ResearchRunStatus;
  metrics: ResearchMetrics;
  answer?: ResearchAnswer | null;
  /** 问题被拆分的说明；事件源可延迟传入以配合入场节奏。 */
  split?: string | null;
  title?: string;
  subtitle?: string;
  /** 尚未完成的任务数；默认按 tasks 状态推导。 */
  runningCount?: number;
  onStop?: () => void;
  onRestart?: () => void;
  className?: string;
}
