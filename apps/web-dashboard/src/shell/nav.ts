import type { View } from "../app/router";

export interface NavItem { id: View; label: string; icon: string }
export interface NavGroup { label: string; items: NavItem[] }
export const NAV_MODES: NavItem[] = [
  { id: "solo", label: "任务执行", icon: "play" },
  { id: "ide", label: "代码与审查", icon: "code" },
];
export const NAV_GROUPS: NavGroup[] = [
  { label: "工作空间", items: [
    { id: "overview", label: "工作概览", icon: "home" },
    { id: "tasks", label: "任务看板", icon: "layers" },
    { id: "assistant", label: "项目助理", icon: "bot" },
  ] },
  { label: "资源与管理", items: [
    { id: "skills", label: "能力资源", icon: "puzzle" },
    { id: "billing", label: "成本中心", icon: "chart" },
    { id: "diagnostics", label: "系统诊断", icon: "activity" },
    { id: "settings", label: "设置", icon: "settings" },
  ] },
];
export const VIEW_LABEL: Record<View, string> = {
  overview: "工作概览", assistant: "项目助理", tasks: "任务看板", solo: "任务执行",
  ide: "代码与审查", skills: "能力资源", billing: "成本中心", diagnostics: "系统诊断", settings: "设置",
};
export const VIEW_GROUP: Record<View, string> = {
  overview: "工作空间", assistant: "工作空间", tasks: "工作空间", solo: "工作空间", ide: "工作空间",
  skills: "资源", billing: "管理", diagnostics: "管理", settings: "管理",
};
