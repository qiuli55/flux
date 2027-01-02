import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Task } from "../api/types";

interface Selection {
  projectId: string | null;
  taskId: string | null;
}

export interface IdeLayoutState {
  leftOpen: boolean;
  bottomOpen: boolean;
  agentOpen: boolean;
}

export interface IdeLayoutActions {
  toggleLeft: () => void;
  toggleBottom: () => void;
  toggleAgent: () => void;
}

interface DesktopWorkspace extends Selection {
  embeddedAvailable: boolean;
  embeddedEnabled: boolean;
  setEmbeddedEnabled: (enabled: boolean) => void;
  initializeProject: (id: string) => void;
  selectProject: (id: string) => void;
  selectTask: (task: Task) => void;
  clearTask: () => void;
  startNewConversation: () => void;
  ideLayout: IdeLayoutState;
  syncIdeLayout: (next: IdeLayoutState) => void;
  bindIdeActions: (actions: IdeLayoutActions | null) => void;
  ideActions: IdeLayoutActions;
}

const WorkspaceContext = createContext<DesktopWorkspace | null>(null);

export function DesktopWorkspaceProvider({ children }: { children: ReactNode }) {
  const [selection, setSelection] = useState<Selection>({ projectId: null, taskId: null });
  const [embeddedAvailable, setEmbeddedAvailable] = useState(false);
  const [embeddedEnabled, setEmbeddedEnabled] = useState(false);
  const [ideLayout, setIdeLayout] = useState<IdeLayoutState>({
    leftOpen: true,
    bottomOpen: false,
    agentOpen: true,
  });
  const ideActionsRef = useRef<IdeLayoutActions | null>(null);

  useEffect(() => {
    let active = true;
    void window.fluxDesktop?.embeddedIdeAvailable?.().then((available) => {
      if (active) setEmbeddedAvailable(available);
    }).catch(() => undefined);
    return () => { active = false; };
  }, []);
  const initializeProject = useCallback((id: string) => {
    setSelection((current) => current.projectId || current.taskId ? current : { projectId: id, taskId: null });
  }, []);
  const selectProject = useCallback((id: string) => {
    setSelection((current) => current.projectId === id ? current : { projectId: id, taskId: null });
  }, []);
  const selectTask = useCallback((task: Task) => {
    setSelection({ projectId: task.project_id, taskId: task.id });
  }, []);
  const startNewConversation = useCallback(() => {
    setSelection((current) => ({ projectId: current.projectId, taskId: null }));
  }, []);
  const clearTask = startNewConversation;
  const syncIdeLayout = useCallback((next: IdeLayoutState) => {
    setIdeLayout((prev) =>
      prev.leftOpen === next.leftOpen &&
      prev.bottomOpen === next.bottomOpen &&
      prev.agentOpen === next.agentOpen
        ? prev
        : next,
    );
  }, []);
  const bindIdeActions = useCallback((actions: IdeLayoutActions | null) => {
    ideActionsRef.current = actions;
  }, []);
  const ideActions = useMemo<IdeLayoutActions>(() => ({
    toggleLeft: () => ideActionsRef.current?.toggleLeft(),
    toggleBottom: () => ideActionsRef.current?.toggleBottom(),
    toggleAgent: () => ideActionsRef.current?.toggleAgent(),
  }), []);

  const value = useMemo(() => ({
    ...selection,
    embeddedAvailable,
    embeddedEnabled,
    setEmbeddedEnabled,
    initializeProject,
    selectProject,
    selectTask,
    clearTask,
    startNewConversation,
    ideLayout,
    syncIdeLayout,
    bindIdeActions,
    ideActions,
  }), [
    selection,
    embeddedAvailable,
    embeddedEnabled,
    initializeProject,
    selectProject,
    selectTask,
    clearTask,
    startNewConversation,
    ideLayout,
    syncIdeLayout,
    bindIdeActions,
    ideActions,
  ]);

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useDesktopWorkspace() {
  return useContext(WorkspaceContext);
}
