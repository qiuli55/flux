import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { Project } from "../../api/types";
import { platform } from "../../app/platform";
import { useDesktopWorkspace } from "../../app/DesktopWorkspace";
import { Icon } from "../../shell/Icon";
import "./workspace-picker.css";

export function WorkspacePicker({ onOverview }: { onOverview?: () => void }) {
  const [root, setRoot] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [projectName, setProjectName] = useState("");
  const workspace = useDesktopWorkspace();
  const queryClient = useQueryClient();
  const projectList = useQuery({ queryKey: ["workspace-projects"], queryFn: api.listProjects, enabled: Boolean(workspace) });
  const createProject = useMutation({
    mutationFn: () => api.createProject({ name: projectName.trim(), repository: null }),
    onSuccess: (project) => {
      queryClient.setQueryData<typeof projectList.data>(["workspace-projects"], (list) => [
        ...(list ?? []).filter((item) => item.id !== project.id), project,
      ]);
      void queryClient.invalidateQueries({ queryKey: ["workspace-projects"] });
      workspace?.selectProject(project.id);
      setProjectName("");
      setOpen(false);
      trigger.current?.focus();
    },
  });
  const desktop = platform.desktop;
  const trigger = useRef<HTMLButtonElement>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        trigger.current?.focus();
      }
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);

  useEffect(() => {
    let alive = true;
    api
      .getWorkspaceRoot()
      .then((payload) => {
        if (alive) setRoot(payload.root);
      })
      .catch(() => {
        if (alive) setError("无法读取工作目录，请重新打开页面重试。");
      });
    const unsubscribe = desktop?.onWorkspaceChanged?.((nextRoot) =>
      setRoot(nextRoot),
    );
    return () => {
      alive = false;
      unsubscribe?.();
    };
  }, [desktop]);

  const initialize = workspace?.initializeProject;
  const selectProject = workspace?.selectProject;
  const rememberProject = useCallback((project: Project) => {
    queryClient.setQueryData<Project[]>(["workspace-projects"], (list) => [
      ...(list ?? []).filter((item) => item.id !== project.id), project,
    ]);
  }, [queryClient]);

  useEffect(() => {
    if (!root || !initialize || workspace?.projectId || workspace?.taskId) return;
    let current = true;
    void api.openLocalProject().then((project) => {
      if (!current) return;
      rememberProject(project);
      initialize(project.id);
    }).catch((reason: unknown) => {
      if (current) setError(reason instanceof Error ? reason.message : "无法登记本地目录");
    });
    return () => { current = false; };
  }, [root, initialize, workspace?.projectId, workspace?.taskId, rememberProject]);

  const choose = async (projectId?: string) => {
    if (!desktop?.chooseWorkspaceRoot || busy) return;
    setBusy(true);
    setError("");
    try {
      const nextRoot = await desktop.chooseWorkspaceRoot();
      if (!nextRoot) return;
      setRoot(nextRoot);
      if (selectProject) {
        const project = await api.openLocalProject(projectId);
        rememberProject(project);
        selectProject(project.id);
      }
      setOpen(false);
      trigger.current?.focus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法打开工作目录");
    } finally {
      setBusy(false);
    }
  };

  const openProject = async (project: Project) => {
    if (!selectProject || busy) return;
    const linked = project.metadata?.local_workspace_root ?? project.repository;
    const folder = typeof linked === "string" && /^(?:[A-Za-z]:[\\/]|[\\/]{2}|\/)/.test(linked) ? linked : null;
    setBusy(true);
    setError("");
    try {
      if (folder && folder !== root && desktop?.activateWorkspaceRoot) {
        setRoot(await desktop.activateWorkspaceRoot(folder));
      }
      selectProject(project.id);
      setOpen(false);
      trigger.current?.focus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法打开项目目录");
    } finally {
      setBusy(false);
    }
  };

  const selectedProject = projectList.data?.find((project) => project.id === workspace?.projectId);
  const directoryName = root
    ? (root.split(/[\\/]/).filter(Boolean).at(-1) ?? root)
    : "Workspace";
  const name = selectedProject?.name ?? directoryName;

  return (
    <div className="flux-workspace-picker">
      <button
        type="button"
        ref={trigger}
        className="flux-workspace-trigger"
        onClick={() => setOpen((value) => !value)}
        title={root || "选择工作目录"}
        aria-label={workspace ? `当前项目：${name}` : undefined}
        aria-expanded={open}
      >
        <Icon name="folder" />
        <span className="flux-workspace-name">{name}</span>
        <span className="flux-workspace-chevron">⌄</span>
      </button>

      {open ? (
        <>
          <button
            type="button"
            className="flux-workspace-backdrop"
            aria-label="关闭工作目录菜单"
            onClick={() => setOpen(false)}
          />
          <div className="flux-workspace-menu">
            <div className="flux-workspace-menu-label">WORKSPACE</div>
            <div className="flux-workspace-current" title={root || undefined}>
              {root || "尚未选择工作目录"}
            </div>
            {error ? (
              <p role="alert" className="flux-workspace-hint">
                {error}
              </p>
            ) : null}
            {workspace ? (
              <>
                <div className="flux-workspace-projects" aria-label="已登记项目">
                  {projectList.isPending ? <p role="status">正在读取项目…</p> : null}
                  {projectList.isError ? <button type="button" onClick={() => void projectList.refetch()}>重试读取项目</button> : null}
                  {projectList.data?.map((project) => (
                    <button
                      key={project.id}
                      type="button"
                      className="flux-workspace-open"
                      aria-pressed={workspace.projectId === project.id}
                      disabled={busy}
                      onClick={() => void openProject(project)}
                    >
                      {project.name}
                    </button>
                  ))}
                </div>
                <form className="flux-workspace-register" onSubmit={(event) => {
                  event.preventDefault();
                  if (projectName.trim() && !createProject.isPending) createProject.mutate();
                }}>
                  <input aria-label="项目名称" placeholder="项目名称" value={projectName} onChange={(event) => setProjectName(event.target.value)} />
                  <button type="submit" className="flux-workspace-open" disabled={!projectName.trim() || createProject.isPending}>登记项目</button>
                  {createProject.isError ? <p role="alert">{createProject.error.message}</p> : null}
                </form>
              </>
            ) : null}
            <button
              type="button"
              className="flux-workspace-open"
              onClick={() => void choose()}
              disabled={busy || !desktop}
            >
              <span>▣</span>
              {busy ? "正在打开…" : "打开本地文件夹…"}
            </button>
            {selectedProject && desktop ? (
              <button type="button" className="flux-workspace-open" disabled={busy}
                onClick={() => void choose(selectedProject.id)}>
                为 {selectedProject.name} 选择本地文件夹…
              </button>
            ) : null}
            {onOverview ? (
              <button type="button" className="flux-workspace-open" onClick={() => {
                setOpen(false);
                onOverview();
              }}>工作概览</button>
            ) : null}
            {!desktop ? (
              <div className="flux-workspace-hint">
                本地目录选择需要使用 Flux 桌面版
              </div>
            ) : null}
          </div>
        </>
      ) : null}
    </div>
  );
}
