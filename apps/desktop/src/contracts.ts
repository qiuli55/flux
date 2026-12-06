export type BackendPhase = "starting" | "ready" | "failed" | "stopped";

export interface DesktopState {
  phase: BackendPhase;
  message: string;
  logs: string[];
  dataDir: string;
}

export interface DesktopPreferences {
  port?: number;
  workspaceRoot?: string;
  bounds?: { width: number; height: number; x?: number; y?: number; maximized?: boolean };
}

export interface NativeIdeRequest {
  projectId?: string;
  taskId?: string;
  changeId?: string;
}
