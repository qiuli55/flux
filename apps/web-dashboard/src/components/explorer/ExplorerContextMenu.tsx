import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import { toast } from "../../app/toast";
import { Modal } from "../../shell/Overlay";
import { Button, Field, Input } from "../../shell/ui";
import "./explorer-context-menu.css";

type ExplorerKind = "file" | "dir" | "root";
interface Target {
  path: string;
  kind: ExplorerKind;
  x: number;
  y: number;
}

type FileAction = {
  kind: "file" | "directory" | "rename" | "delete";
  target: Target;
  projectId: string;
};
const ACTION_LABELS = {
  file: "新建文件",
  directory: "新建文件夹",
  rename: "重命名",
  delete: "删除",
};

function getRelativePath(row: HTMLElement): string {
  const parts: string[] = [];
  let li: HTMLElement | null = row.closest("li");
  while (li) {
    const directRow = Array.from(li.children).find(
      (child) =>
        child instanceof HTMLElement && child.classList.contains("t-row"),
    ) as HTMLElement | undefined;
    const name = directRow?.querySelector(".t-name")?.textContent?.trim();
    if (name) parts.unshift(name);
    const parentList = li.parentElement?.closest("li");
    li = parentList instanceof HTMLElement ? parentList : null;
  }
  if (parts.length <= 1) return "";
  parts.shift();
  return parts.join("/");
}

function joinPath(base: string, name: string): string {
  const cleanBase = base.replace(/\\+$/g, "").replace(/^\\+|^\/+/g, "");
  const cleanName = name.replace(/^[\\/]+/, "");
  return cleanBase ? `${cleanBase}/${cleanName}` : cleanName;
}

async function copyText(value: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(value);
    toast("已复制路径");
  } catch {
    toast("无法访问系统剪贴板，请检查桌面权限", "error");
  }
}

export function ExplorerContextMenu() {
  const [target, setTarget] = useState<Target | null>(null);
  const [workspaceRoot, setWorkspaceRoot] = useState("");
  const [projectId, setProjectId] = useState<string | null>(null);
  const [action, setAction] = useState<FileAction | null>(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const rowRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (target)
      menuRef.current?.querySelector<HTMLButtonElement>("button")?.focus();
  }, [target]);

  useEffect(() => {
    const readProject = () => {
      const root = document.querySelector<HTMLElement>(".view-ide");
      return root?.dataset.projectId || null;
    };
    setProjectId(readProject());

    const onContextMenu = (event: MouseEvent) => {
      const raw =
        event.target instanceof Element
          ? event.target.closest(".view-ide .t-row")
          : null;
      if (!(raw instanceof HTMLElement)) return;
      setProjectId(readProject());
      const row = raw;
      const ownerLi = row.closest("li");
      const kind: ExplorerKind = row.classList.contains("is-file")
        ? "file"
        : ownerLi?.classList.contains("t-root")
          ? "root"
          : "dir";
      const path = getRelativePath(row);
      event.preventDefault();
      rowRef.current = row;
      setTarget({
        path,
        kind,
        x: Math.max(8, Math.min(event.clientX, window.innerWidth - 240)),
        y: Math.max(8, Math.min(event.clientY, window.innerHeight - 320)),
      });
      const root = document.querySelector<HTMLElement>(".view-ide");
      setWorkspaceRoot(root?.dataset.workspaceRoot || "");
    };

    const close = () => setTarget(null);
    const openWithKeyboard = (event: KeyboardEvent) => {
      if (
        event.key !== "ContextMenu" &&
        !(event.shiftKey && event.key === "F10")
      )
        return;
      const row =
        event.target instanceof Element
          ? event.target.closest(".view-ide .t-row")
          : null;
      if (!(row instanceof HTMLElement)) return;
      event.preventDefault();
      const rect = row.getBoundingClientRect();
      row.dispatchEvent(
        new MouseEvent("contextmenu", {
          bubbles: true,
          clientX: rect.left + 20,
          clientY: rect.bottom,
        }),
      );
    };
    document.addEventListener("contextmenu", onContextMenu);
    document.addEventListener("keydown", openWithKeyboard);
    window.addEventListener("pointerdown", close);
    window.addEventListener("scroll", close, true);
    const onCreateFromHeader = (event: Event) => {
      const kind = (event as CustomEvent<"file" | "directory">).detail;
      if (kind !== "file" && kind !== "directory") return;
      const pid = readProject();
      if (!pid) {
        toast("当前没有可用的 Workspace Project", "error");
        return;
      }
      setProjectId(pid);
      setAction({
        kind,
        target: { path: "", kind: "root", x: 0, y: 0 },
        projectId: pid,
      });
      setName("");
      setError(null);
      setTarget(null);
    };
    window.addEventListener("flux:explorer-create", onCreateFromHeader);
    return () => {
      document.removeEventListener("contextmenu", onContextMenu);
      document.removeEventListener("keydown", openWithKeyboard);
      window.removeEventListener("pointerdown", close);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("flux:explorer-create", onCreateFromHeader);
    };
  }, []);

  const openAction = (kind: FileAction["kind"]) => {
    if (!target) return;
    if (!projectId) {
      toast("当前没有可用的 Workspace Project", "error");
      return;
    }
    setAction({ kind, target, projectId });
    setName(
      kind === "rename" ? target.path.split("/").at(-1) || target.path : "",
    );
    setError(null);
    setTarget(null);
  };
  const closeAction = () => {
    if (busy) return;
    setAction(null);
    requestAnimationFrame(() => rowRef.current?.focus());
  };
  const submit = async () => {
    if (!action || busy) return;
    const clean = name.trim();
    if (action.kind !== "delete" && !clean) return;
    const item = action.target;
    const parent = item.path.includes("/")
      ? item.path.slice(0, item.path.lastIndexOf("/"))
      : "";
    setBusy(true);
    setError(null);
    try {
      if (action.kind === "delete") {
        await api.deleteWorkspacePath(action.projectId, item.path);
        toast(`已删除 ${item.path}`);
      } else if (action.kind === "rename") {
        await api.renameWorkspacePath(
          action.projectId,
          item.path,
          joinPath(parent, clean),
        );
        toast(`已重命名为 ${clean}`);
      } else {
        const path = joinPath(item.kind === "file" ? parent : item.path, clean);
        if (action.kind === "directory")
          await api.createWorkspaceDirectory(action.projectId, path);
        else await api.createWorkspaceFile(action.projectId, path);
        toast(`已创建 ${path}`);
      }
      setAction(null);
      window.dispatchEvent(new Event("flux:explorer-refresh"));
      requestAnimationFrame(() => rowRef.current?.focus());
    } catch (error) {
      setError(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const openTarget = () => {
    if (!target) return;
    const row = Array.from(
      document.querySelectorAll<HTMLElement>(".view-ide .t-row"),
    ).find((item) => getRelativePath(item) === target.path);
    if (row) row.click();
    setTarget(null);
  };

  const relativeCopy = target?.path || ".";
  const absoluteCopy = workspaceRoot
    ? `${workspaceRoot.replace(/[\\/]+$/, "")}${workspaceRoot.includes("\\") ? "\\" : "/"}${relativeCopy.replace(/\//g, workspaceRoot.includes("\\") ? "\\" : "/")}`
    : relativeCopy;

  return (
    <>
      {target ? (
        <div
          ref={menuRef}
          className="explorer-context-menu"
          style={{ left: target.x, top: target.y }}
          role="menu"
          aria-label="文件操作"
          onPointerDown={(event) => event.stopPropagation()}
          onKeyDown={(event) => {
            const buttons = [
              ...(menuRef.current?.querySelectorAll<HTMLButtonElement>(
                "button",
              ) ?? []),
            ];
            const index = buttons.indexOf(
              document.activeElement as HTMLButtonElement,
            );
            if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
              event.preventDefault();
              const next =
                event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? buttons.length - 1
                    : (index +
                        (event.key === "ArrowDown" ? 1 : -1) +
                        buttons.length) %
                      buttons.length;
              buttons[next]?.focus();
            } else if (event.key === "Escape" || event.key === "Tab") {
              event.preventDefault();
              setTarget(null);
              rowRef.current?.focus();
            }
          }}
        >
          {target.kind === "file" ? (
            <button type="button" role="menuitem" onClick={openTarget}>
              打开
            </button>
          ) : null}
          <button
            type="button"
            role="menuitem"
            onClick={() => {
              window.dispatchEvent(new Event("flux:open-human-terminal"));
              setTarget(null);
            }}
          >
            打开 Human Terminal
          </button>
          {target.kind === "file" ||
          target.kind === "dir" ||
          target.kind === "root" ? (
            <>
              <button
                type="button"
                role="menuitem"
                onClick={() => openAction("file")}
              >
                新建文件
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => openAction("directory")}
              >
                新建文件夹
              </button>
            </>
          ) : null}
          {target.kind !== "root" ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => openAction("rename")}
            >
              重命名
            </button>
          ) : null}
          {target.kind !== "root" ? (
            <button
              type="button"
              role="menuitem"
              className="danger"
              onClick={() => openAction("delete")}
            >
              删除
            </button>
          ) : null}
          <div className="explorer-context-separator" />
          <button
            type="button"
            role="menuitem"
            onClick={() => void copyText(relativeCopy)}
          >
            复制相对路径
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => void copyText(absoluteCopy)}
          >
            复制绝对路径
          </button>
        </div>
      ) : null}
      <Modal
        open={action !== null}
        title={action ? ACTION_LABELS[action.kind] : "文件操作"}
        onClose={closeAction}
        footer={
          <>
            <Button onClick={closeAction} disabled={busy}>
              取消
            </Button>
            <Button
              variant={action?.kind === "delete" ? "danger" : "primary"}
              busy={busy}
              disabled={action?.kind !== "delete" && !name.trim()}
              onClick={() => void submit()}
            >
              {action?.kind === "delete" ? "确认删除" : "保存"}
            </Button>
          </>
        }
      >
        {action?.kind === "delete" ? (
          <p>
            确定删除「{action.target.path}」
            {action.target.kind === "dir" ? "及其全部内容" : ""}
            ？此操作不可自动恢复。
          </p>
        ) : (
          <Field
            label={action?.kind === "rename" ? "新名称" : "名称"}
            required
            hint={`位置：${action?.target.path || "工作区根目录"}`}
          >
            <Input
              autoFocus
              value={name}
              disabled={busy}
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void submit();
                }
              }}
            />
          </Field>
        )}
        {error ? (
          <p
            role="alert"
            className="fx-notice fx-error"
            style={{ marginTop: 16 }}
          >
            {error}
          </p>
        ) : null}
      </Modal>
    </>
  );
}
