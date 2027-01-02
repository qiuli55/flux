import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../api/client";
import { platform } from "../../app/platform";
import { useDesktopWorkspace } from "../../app/DesktopWorkspace";
import { Icon } from "../../shell/Icon";
import "./workspace-picker.css";

export function WorkspacePicker({ onOverview }: { onOverview?: () => void }) {
  const [root, setRoot] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [projectName, setProjectName] = useState("");
  const [creating, setCreating] = useState(false);
  const [folders, setFolders] = useState<Record<string, string[]>>(() => {
    try { return JSON.parse(window.localStorage.getItem("flux.workspace.project-folders") ?? "{}") as Record<string, string[]>; }
    catch { return {}; }
  });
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
      setCreating(false);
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

  const choose = async () => {
    if (!desktop?.chooseWorkspaceRoot) {
      setOpen(false);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const nextRoot = await desktop.chooseWorkspaceRoot();
      if (nextRoot) {
        setRoot(nextRoot);
        if (workspace?.projectId) {
          const next = { ...folders, [workspace.projectId]: [...new Set([...(folders[workspace.projectId] ?? []), nextRoot])] };
          setFolders(next);
          window.localStorage.setItem("flux.workspace.project-folders", JSON.stringify(next));
          window.dispatchEvent(new Event("flux:workspace-folders-changed"));
        }
      }
      setOpen(false);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法打开工作目录");
    } finally {
      setBusy(false);
    }
  };

  const directoryName = root
    ? (root.split(/[\\/]/).filter(Boolean).at(-1) ?? root)
    : "Workspace";
  const name = projectList.data?.find((project) => project.id === workspace?.projectId)?.name ?? directoryName;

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
                      onClick={() => {
                        workspace.selectProject(project.id);
                        setOpen(false);
                        trigger.current?.focus();
                      }}
                    >
                      {project.name}
                    </button>
                  ))}
                </div>
                <div className="flux-workspace-project-actions">
                  <button type="button" className="flux-workspace-open" onClick={() => setCreating((value) => !value)}>
                    <Icon name="plus" /><span>{creating ? "取消新建项目" : "新建项目"}</span>
                  </button>
                  {workspace.projectId ? <button type="button" className="flux-workspace-open" disabled={busy || !desktop} onClick={() => void choose()}>
                    <Icon name="folderplus" /><span>{busy ? "正在选择文件夹…" : "添加本地文件夹…"}</span>
                  </button> : null}
                </div>
                {creating ? <form className="flux-workspace-register" onSubmit={(event) => {
                  event.preventDefault();
                  if (projectName.trim() && !createProject.isPending) createProject.mutate();
                }}>
                  <input aria-label="项目名称" placeholder="项目名称" value={projectName} onChange={(event) => setProjectName(event.target.value)} />
                  <button type="submit" className="flux-workspace-open" disabled={!projectName.trim() || createProject.isPending}>登记项目</button>
                  {createProject.isError ? <p role="alert">{createProject.error.message}</p> : null}
                </form> : null}
                {workspace.projectId && (folders[workspace.projectId] ?? []).length > 0 ? <div className="flux-workspace-folders" aria-label="项目文件夹">
                  <div className="flux-workspace-menu-label">项目文件夹</div>
                  {(folders[workspace.projectId] ?? []).map((folder) => <div key={folder} title={folder} className="flux-workspace-folder"><Icon name="folder" /><span>{folder.split(/[\\/]/).filter(Boolean).at(-1) ?? folder}</span></div>)}
                </div> : null}
              </>
            ) : null}
            {!workspace?.projectId ? <button
              type="button"
              className="flux-workspace-open"
              onClick={() => void choose()}
              disabled={busy || !desktop}
            >
              <span>▣</span>
              {busy ? "正在打开…" : "选择本地文件夹…"}
            </button> : null}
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
