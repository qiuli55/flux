import type { View } from "../app/router";

export interface NavItem { id: View; label: string; icon: string }
export interface NavGroup { label: string; items: NavItem[] }
export const NAV_MODES: NavItem[] = [
  { id: "assistant", label: "主助理", icon: "bot" },
  { id: "solo", label: "任务执行", icon: "play" },
  { id: "ide", label: "代码与审查", icon: "code" },
];
export const NAV_GROUPS: NavGroup[] = [
  { label: "工作空间", items: [
    { id: "overview", label: "工作概览", icon: "home" },
    { id: "tasks", label: "任务看板", icon: "layers" },
  ] },
  { label: "研究", items: [
    { id: "research", label: "深度研究", icon: "brain" },
  ] },
  { label: "资源与管理", items: [
    { id: "artifacts", label: "创作", icon: "layers" },
    { id: "automations", label: "自动化", icon: "clock" },
    { id: "library", label: "文件库", icon: "folder" },
    { id: "skills", label: "能力资源", icon: "puzzle" },
    { id: "billing", label: "成本中心", icon: "chart" },
    { id: "diagnostics", label: "系统诊断", icon: "activity" },
    { id: "settings", label: "设置", icon: "settings" },
  ] },
];
export const VIEW_LABEL: Record<View, string> = {
  overview: "工作概览", assistant: "主助理", tasks: "任务看板", solo: "任务执行",
  ide: "代码与审查", research: "深度研究", artifacts: "创作", automations: "自动化", library: "文件库",
  skills: "能力资源", billing: "成本中心", diagnostics: "系统诊断", settings: "设置",
};
export const VIEW_GROUP: Record<View, string> = {
  overview: "工作空间", assistant: "开始工作", tasks: "工作空间", solo: "开始工作", ide: "开始工作",
  research: "研究",
  artifacts: "资源", automations: "资源", library: "资源",
  skills: "资源", billing: "管理", diagnostics: "管理", settings: "管理",
};
