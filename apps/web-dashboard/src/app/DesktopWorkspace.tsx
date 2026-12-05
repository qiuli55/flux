import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import type { Task } from "../api/types";

interface Selection {
  projectId: string | null;
  taskId: string | null;
}

interface DesktopWorkspace extends Selection {
  initializeProject: (id: string) => void;
  selectProject: (id: string) => void;
  selectTask: (task: Task) => void;
  clearTask: () => void;
}

const WorkspaceContext = createContext<DesktopWorkspace | null>(null);

export function DesktopWorkspaceProvider({ children }: { children: ReactNode }) {
  const [selection, setSelection] = useState<Selection>({ projectId: null, taskId: null });
  const initializeProject = useCallback((id: string) => {
    setSelection((current) => current.projectId || current.taskId ? current : { projectId: id, taskId: null });
  }, []);
  const selectProject = useCallback((id: string) => {
    setSelection((current) => current.projectId === id ? current : { projectId: id, taskId: null });
  }, []);
  const selectTask = useCallback((task: Task) => {
    setSelection({ projectId: task.project_id, taskId: task.id });
  }, []);
  const clearTask = useCallback(() => {
    setSelection((current) => ({ ...current, taskId: null }));
  }, []);
  const value = useMemo(() => ({ ...selection, initializeProject, selectProject, selectTask, clearTask }), [
    selection, initializeProject, selectProject, selectTask, clearTask,
  ]);

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useDesktopWorkspace() {
  return useContext(WorkspaceContext);
}
