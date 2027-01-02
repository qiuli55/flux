/**
 * IDE · 工作台（设计稿 v2 视图②）。
 *
 * 类名、结构与设计稿逐条一致；所有内容都是真实数据，没有内置示例文件：
 * - 文件树 / 编辑器：GET /projects/{id}/files(|/content)（Monaco + LSP；桌面端可直接保存落盘）
 * - 变更 Tab：GET /workspace/changes + accept/apply/reject
 * - Git 面板与状态栏：GET /git/status、POST /git/commit
 * - Agent 面板：GET /agents + 当前任务（GET /tasks、GET /tasks/{id}/messages）
 *
 * 设计稿里没有后端支撑的面板（Terminal/Problems/Tests）落地为三个真实面板：
 * AI 任务流（任务消息）· 变更（待审/已落盘）· Git（真实工作区状态）。
 */
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, MouseEvent as ReactMouseEvent, ReactNode } from "react";

import { ApiError, api } from "../api/client";
import type {
  AgentHandle,
  Change,
  DshRun,
  DshStatus,
  FileContent,
  FileEntry,
  GitCommit,
  GitFileStatus,
  GitStatus,
  IdeCatalog,
  Project,
  RecoveryItem,
  SearchHit,
  Task,
  TaskMessage,
  TerminalEvent,
  DshModels,
} from "../api/types";
import { isPermissionMode, type PermissionMode } from "../api/types";
import { openCommandPalette, setIdeIntentHandler, type IdeIntent } from "../app/commands";
import { useDesktopWorkspace } from "../app/DesktopWorkspace";
import { parseUnifiedDiff } from "../app/diff";
import { isReviewableChange, PROPOSAL_STATUS, verificationLabel } from "../app/proposalReview";
import { openTerminalWindow } from "../app/terminalWindow";
import { toast } from "../app/toast";
import { MOBILE_QUERY, useMediaQuery } from "../app/useMediaQuery";
import { MonacoCodeArea } from "../components/ide/MonacoCodeArea";
import { NativeIdeButton } from "../components/ide/NativeIdeButton";
import { EmbeddedIdeSurface } from "../components/ide/EmbeddedIdeSurface";
import { ProposalVerification } from "../components/ide/ProposalVerification";
import { Modal } from "../shell/Overlay";
import { Icon } from "../shell/Icon";
import type { LspStatus } from "../components/ide/lspClient";
import { clockOf } from "../components/solo/SoloChat";
import { StreamTimeline } from "../components/stream/StreamTimeline";
import { ensureRunningSnapshot } from "../components/stream/streamModel";
import { useTaskStream } from "../components/stream/useTaskStream";
import { buildCompletionMessages, type AiCompletionInput } from "../utils/completion";
import { ComposerAttachmentMenu, type AttachmentItem } from "../components/solo/ComposerAttachmentMenu";
import { PermissionModeSelect } from "../components/permission/PermissionModeSelect";
import { useTaskPermissionMode } from "../components/permission/useTaskPermissionMode";
import { useBuiltinModelSelection } from "../components/solo/useBuiltinModelSelection";
import { usePrefs } from "../shell/prefs";

const HumanTerminalPanel = lazy(() => import("../components/terminal/HumanTerminalPanel")
  .then((module) => ({ default: module.HumanTerminalPanel })));

/** 后端允许的最大展开层数（MAX_TREE_DEPTH） */
const MAX_DEPTH = 4;
const LS_COMMIT_TOUCHED = "flux.ide.commitTouched";
const LS_RECENT_FILES = "flux.ide.recentFiles";
/** Agent 对话（右栏增量改码）的本地留存：会话 id 与对话记录按项目分开存 */
const LS_AGENT_SESSION = "flux.ide.agent.session";
const LS_AGENT_CHAT = "flux.ide.agent.chat";
const LS_AGENT_WIDTH = "flux.ide.agent.width";
/** Agent 面板宽度（px）的合法区间 */
const AGENT_W_MIN = 260;
const AGENT_W_MAX = 720;

/** 右栏对话里的一条：用户指令，或 Agent 的回执 */
interface AgentTurn {
  id: string;
  role: "user" | "agent";
  text: string;
  status: "running" | "done" | "failed" | "stopped";
  runId?: string;
  durationMs?: number | null;
}

/** Run 是否已到终态（后端用字符串返回 DshRunStatus，统一按小写比对待） */
function isRunSettled(run: DshRun): boolean {
  return !["pending", "starting", "running"].includes(String(run.status).toLowerCase());
}

/** Run 是否成功结束 */
function isRunOk(run: DshRun): boolean {
  return String(run.status).toLowerCase() === "completed";
}

/** 这次 Run 要展示的文本：优先终态总结，其次累积的助手消息片段，最后才是错误原因 */
function runText(run: DshRun): string {
  if (run.final_response.trim()) return run.final_response.trim();
  const joined = run.events
    .filter((event) => event.event_type === "assistant/message" && event.text)
    .map((event) => String(event.text))
    .join("\n")
    .trim();
  if (joined) return joined;
  return run.error ? `执行失败：${run.error}` : "";
}

function agentChatKey(projectId: string | null): string {
  return `${LS_AGENT_CHAT}.${projectId ?? "none"}`;
}

function agentSessionKey(projectId: string | null): string {
  return `${LS_AGENT_SESSION}.${projectId ?? "none"}`;
}

/** 读回某个项目上次的对话；上次没收尾的「执行中」在重载后不可能还在跑，按已停止落定 */
function readAgentChat(projectId: string | null): AgentTurn[] {
  try {
    const stored = JSON.parse(window.localStorage.getItem(agentChatKey(projectId)) ?? "[]") as unknown;
    if (!Array.isArray(stored)) return [];
    return stored
      .filter((item): item is AgentTurn => typeof item === "object" && item !== null && "role" in item && "text" in item)
      .map((item) => (item.status === "running" ? { ...item, status: "stopped" as AgentTurn["status"] } : item));
  } catch {
    return [];
  }
}

function readAgentWidth(): number {
  const stored = Number(window.localStorage.getItem(LS_AGENT_WIDTH));
  return Number.isFinite(stored) && stored >= AGENT_W_MIN && stored <= AGENT_W_MAX ? stored : 348;
}

type RailPanel = "files" | "search" | "git" | "changes" | "debug" | "ext";
type BottomTab = "terminal" | "problems" | "flow" | "changes";
const IDE_TOOLS = [
  { panel: "files", icon: "files", label: "资源管理器" },
  { panel: "search", icon: "search", label: "搜索" },
  { panel: "git", icon: "git", label: "源代码管理" },
  { panel: "changes", icon: "diff", label: "变更审核" },
] as const;
/** 移动端（≤860px）侧栏抽屉：文件与 Agent 二选一，其余面板走底部面板 */
type MobilePanel = "none" | "files" | "agent";
/** 编辑器里的特殊 Tab（不是文件路径） */
const CHANGES_TAB = "changes";

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/* ---------- 文件类型图标 ---------- */

/** 文件类型：决定用哪个线描字形、以及 CSS 里按类型取哪种全局令牌配色。 */
type FileKind =
  | "folder"
  | "folder-open"
  | "code"
  | "py"
  | "config"
  | "style"
  | "markup"
  | "doc"
  | "shell"
  | "image"
  | "lock"
  | "diff";

/** 统一 16×16 线描字形，只用 currentColor 描边；颜色一律交给 CSS，不在这里写死。 */
const FILE_GLYPHS: Record<FileKind, ReactNode> = {
  folder: <path d="M2.4 12.6V5.6a1 1 0 0 1 1-1h2.9l1.5 2h5.2a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1z" />,
  "folder-open": (
    <>
      <path d="M2.4 12.6V5.6a1 1 0 0 1 1-1h2.9l1.5 2h5.2a1 1 0 0 1 1 1v1.4" />
      <path d="M2.4 12.6l1.4-3.4h10.4l-1.4 3.4z" />
    </>
  ),
  code: <path d="M6.2 5.2 3.6 8l2.6 2.8M9.8 5.2 12.4 8l-2.6 2.8" />,
  py: <path d="M6.2 5.2 3.6 8l2.6 2.8M9.8 5.2 12.4 8l-2.6 2.8" />,
  config: <path d="M6.6 3.3c-1.1 0-1.3.8-1.3 1.8s-.2 2-1.2 2.5c1 .5 1.2 1.5 1.2 2.5s.2 1.8 1.3 1.8M9.4 3.3c1.1 0 1.3.8 1.3 1.8s.2 2 1.2 2.5c-1 .5-1.2 1.5-1.2 2.5s-.2 1.8-1.3 1.8" />,
  style: <path d="M6.4 3.2 5.4 12.8M10.6 3.2 9.6 12.8M3.4 6.4h9.2M2.8 9.6h9.2" />,
  markup: <path d="M6 4.8 3 8l3 3.2M10 4.8 13 8l-3 3.2M9.2 3.4l-2.4 9.2" />,
  doc: (
    <>
      <path d="M4.2 2.6h4.6l3 3v7.8H4.2z" />
      <path d="M8.8 2.6v3h3" />
      <path d="M6.2 8.4h3.6M6.2 10.6h3.6" />
    </>
  ),
  shell: <path d="M4.2 5.4 7 8l-2.8 2.6M8.6 12.4h3.2" />,
  image: (
    <>
      <path d="M2.8 4.4h10.4v7.2H2.8z" />
      <path d="M2.8 9.6 6 6.8l2 1.8 2.6-2.4 2.6 2.4" />
      <circle cx="6.1" cy="6.4" r="0.9" />
    </>
  ),
  lock: (
    <>
      <path d="M5.2 7.4h5.6v4.4H5.2z" />
      <path d="M6.6 7.4V5.9a1.4 1.4 0 0 1 2.8 0v1.5" />
    </>
  ),
  diff: <path d="M5.2 3.2v9.6M10.8 3.2v9.6M6.8 6.4h2.4M8 5.2v2.4M6.8 9.6h2.4" />,
};

/** 按扩展名判定文件类型；认不出来的一律当普通文本。 */
function fileKind(path: string): FileKind {
  const name = path.split("/").pop() ?? path;
  const ext = name.includes(".") ? name.slice(name.lastIndexOf(".") + 1).toLowerCase() : "";
  if (/^(tsx?|jsx?|mjs|cjs|vue|svelte)$/.test(ext)) return "code";
  if (/^(py|pyi)$/.test(ext)) return "py";
  if (/^(json|jsonc|json5|yml|yaml|toml|ini|cfg|conf|env)$/.test(ext)) return "config";
  if (/^(css|scss|less|sass|styl)$/.test(ext)) return "style";
  if (/^(html?|xml|svg)$/.test(ext)) return "markup";
  if (/^(md|markdown|mdx|rst)$/.test(ext)) return "doc";
  if (/^(sh|bash|zsh|fish)$/.test(ext)) return "shell";
  if (/^(png|jpe?g|gif|webp|ico|bmp|avif)$/.test(ext)) return "image";
  if (/^(lock|sum)$/.test(ext)) return "lock";
  return "doc";
}

/** 文件树 / 编辑器标签 / 搜索结果 / 快速打开共用的文件图标。 */
function FileIcon({ kind }: { kind: FileKind }) {
  return (
    <span className={`t-ic t-${kind}`} aria-hidden="true">
      <svg viewBox="0 0 16 16">{FILE_GLYPHS[kind]}</svg>
    </span>
  );
}

/** 状态栏的语言服务器状态文案 */
const LSP_LABEL: Record<LspStatus, string> = {
  idle: "无 LSP",
  connecting: "LSP 连接中",
  initializing: "LSP 初始化",
  ready: "LSP 就绪",
  error: "LSP 异常",
  closed: "LSP 已断开",
};

/** 状态栏右下角的语言标签 */
function langLabel(path: string): string {
  const name = path.split("/").pop() ?? path;
  const table: [RegExp, string][] = [
    [/\.tsx$/, "TypeScript JSX"],
    [/\.ts$/, "TypeScript"],
    [/\.jsx$/, "JavaScript JSX"],
    [/\.(js|mjs|cjs)$/, "JavaScript"],
    [/\.json$/, "JSON"],
    [/\.md$/, "Markdown"],
    [/\.py$/, "Python"],
    [/\.css$/, "CSS"],
    [/\.html$/, "HTML"],
    [/\.(yml|yaml)$/, "YAML"],
    [/\.toml$/, "TOML"],
    [/\.sh$/, "Shell Script"],
  ];
  for (const [pattern, label] of table) {
    if (pattern.test(name)) return label;
  }
  return "纯文本";
}

/* ---------- 文件树 ---------- */

interface TreeNode {
  name: string;
  path: string;
  kind: "dir" | "file";
  children: TreeNode[];
}

/** 后端给的是带完整相对路径的扁平条目，这里按路径拼成树 */
function buildTree(entries: FileEntry[]): TreeNode[] {
  const root: TreeNode[] = [];
  const index = new Map<string, TreeNode>();
  for (const entry of [...entries].sort((a, b) => a.path.localeCompare(b.path))) {
    const parts = entry.path.split("/");
    let level = root;
    let prefix = "";
    parts.forEach((part, i) => {
      prefix = prefix ? `${prefix}/${part}` : part;
      const isLeaf = i === parts.length - 1;
      let node = index.get(prefix);
      if (!node) {
        node = {
          name: part,
          path: prefix,
          kind: isLeaf ? entry.kind : "dir",
          children: [],
        };
        index.set(prefix, node);
        level.push(node);
      }
      level = node.children;
    });
  }
  const sortLevel = (nodes: TreeNode[]): TreeNode[] => {
    nodes.sort((a, b) => (a.kind === b.kind ? a.name.localeCompare(b.name) : a.kind === "dir" ? -1 : 1));
    nodes.forEach((node) => sortLevel(node.children));
    return nodes;
  };
  return sortLevel(root);
}

/** 合并新拉取到的条目（按 path 去重） */
function mergeEntries(current: FileEntry[], incoming: FileEntry[]): FileEntry[] {
  const seen = new Set(current.map((entry) => entry.path));
  return [...current, ...incoming.filter((entry) => !seen.has(entry.path))];
}

/** git status --porcelain 的一行 → 状态字母 */
function gitLetter(file: GitFileStatus): string {
  if (file.untracked) return "U";
  const worktree = file.worktree_status.trim();
  const index = file.index_status.trim();
  return worktree || index || "M";
}

/** 变更状态 → 中文标签与徽标类 */
function changeBadge(change: Change): { label: string; cls: string } {
  const cls = change.status === "applied" ? "b-ok" : isReviewableChange(change) || change.status === "applying" ? "b-run" : "";
  return { label: PROPOSAL_STATUS[change.status], cls };
}

/** 变更语义（P1-1）→ git 风格的字母与中文说明 */
function kindLetter(kind: Change["kind"]): string {
  if (kind === "create") return "A";
  if (kind === "delete") return "D";
  return "M";
}

function kindLabel(kind: Change["kind"]): string {
  if (kind === "create") return "新建";
  if (kind === "delete") return "删除";
  return "修改";
}

/** 落盘失败日志 → 一行结论（优先 pytest 的 FAILED 行与计数行，见 F-01） */
interface Problem {
  id: string;
  severity: "error" | "warning";
  source: "Agent" | "Test" | "Build" | "Apply" | "Recovery";
  message: string;
  path: string | null;
  line: number | null;
  changeId?: string;
}

function parseProblemLocation(text: string): { path: string | null; line: number | null } {
  const match = text.match(/(?:^|\s)([^\s:]+\.(?:py|ts|tsx|js|jsx|json|css|md|yml|yaml)):(\d+)(?::(\d+))?/);
  return match ? { path: match[1] ?? null, line: Number(match[2]) } : { path: null, line: null };
}

function terminalProblemSource(command: string | null): "Agent" | "Test" | "Build" {
  const text = command ?? "";
  if (/\b(pytest|vitest|jest|npm\s+(?:run\s+)?test|pnpm\s+(?:run\s+)?test|yarn\s+(?:run\s+)?test|cargo\s+test|go\s+test|ruff|eslint|mypy|pyright)\b/i.test(text)) {
    return "Test";
  }
  if (/\b(build|vite|webpack|tsc|npm\s+(?:run\s+)?build|pnpm\s+(?:run\s+)?build|yarn\s+(?:run\s+)?build|cargo\s+build)\b/i.test(text)) {
    return "Build";
  }
  return "Agent";
}

function parseTerminalDiagnosticLine(text: string): {
  path: string | null;
  line: number | null;
  message: string;
  severity: "error" | "warning";
} | null {
  const line = text.trim();
  if (!line) return null;

  const ts = line.match(/^(.+?)\((\d+),(\d+)\):\s*(error|warning)\b(?:\s+[^:]+:)?\s*(.*)$/i);
  if (ts) {
    return {
      path: ts[1]?.trim() ?? null,
      line: Number(ts[2]),
      message: ts[5]?.trim() || line,
      severity: ts[4]?.toLowerCase() === "warning" ? "warning" : "error",
    };
  }

  const colon = line.match(/^(.*?\.(?:py|ts|tsx|js|jsx|json|css|md|yml|yaml)):(\d+)(?::(\d+))?\s*(?::|-)?\s*(?:(error|warning)\b[^:]*:\s*)?(.*)$/i);
  if (colon) {
    const message = colon[5]?.trim() || "";
    const severity = colon[4]?.toLowerCase() === "warning" || /\bwarning\b/i.test(line) ? "warning" : "error";
    if (message || /\b(?:error|failed|failure|exception|traceback)\b/i.test(line)) {
      return { path: colon[1]?.trim() ?? null, line: Number(colon[2]), message: message || line, severity };
    }
  }

  const traceback = line.match(/^File ["'](.+?)["'], line (\d+)/);
  if (traceback) {
    return {
      path: traceback[1]?.trim() ?? null,
      line: Number(traceback[2]),
      message: line,
      severity: "error",
    };
  }

  const failed = line.match(/^FAILED\s+(.+?)(?:\s+-\s+(.+))?$/i);
  if (failed) {
    return {
      path: failed[1]?.split("::")[0]?.trim() ?? null,
      line: null,
      message: failed[2]?.trim() || line,
      severity: "error",
    };
  }

  return null;
}

function failureSummary(log: string): string {
  const lines = log.split("\n").map((line) => line.trim()).filter(Boolean);
  const failed = lines.find((line) => /^FAILED\b/.test(line));
  const counts = lines.find((line) => /^\d+\s+(failed|passed|error)/i.test(line));
  const shortCounts = counts?.replace(/\s+in\s+[\d.]+s$/, "");
  if (shortCounts && failed) return `${shortCounts} · ${failed}`;
  if (failed) return failed;
  if (shortCounts) return shortCounts;
  return lines[0] ?? "未知原因";
}

export function IdePage({ active = true, onBackToSolo, onOpenSettings }: {
  active?: boolean;
  onBackToSolo: () => void;
  onOpenSettings: () => void;
}) {
  const desktopWorkspace = useDesktopWorkspace();
  const prefs = usePrefs();
  const builtin = useBuiltinModelSelection("dsh");
  const [agentAttachments, setAgentAttachments] = useState<AttachmentItem[]>([]);
  const [agentModelChoices, setAgentModelChoices] = useState<DshModels | null>(null);
  const [agentModel, setAgentModel] = useState(() => window.localStorage.getItem("flux.ide.agent.model") ?? "");
  const [agentPermission, setAgentPermission] = useState<PermissionMode>(() => {
    const saved = window.localStorage.getItem("flux.ide.agent.permission");
    return isPermissionMode(saved) ? saved : prefs.permissionMode;
  });
  const desktopMode = Boolean(desktopWorkspace);
  const initializeProject = desktopWorkspace?.initializeProject;
  const sharedTaskId = desktopWorkspace?.taskId;
  /** 任务流事件到达时的数据刷新入口（由下方 SSE 效果注册） */
  const taskRefreshRef = useRef<(() => void) | null>(null);
  const taskBound = desktopMode && Boolean(sharedTaskId);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectFolders, setProjectFolders] = useState<Record<string, string[]>>(() => {
    try { return JSON.parse(window.localStorage.getItem("flux.workspace.project-folders") ?? "{}") as Record<string, string[]>; }
    catch { return {}; }
  });
  const [localProjectId, setProjectId] = useState<string | null>(null);
  const projectId = desktopWorkspace ? desktopWorkspace.projectId : localProjectId;
  const agentScope = sharedTaskId ? `task:${sharedTaskId}` : projectId;
  const [projectOpen, setProjectOpen] = useState(false);
  const [quickOpen, setQuickOpen] = useState(false);
  const [quickOpenQuery, setQuickOpenQuery] = useState("");
  const desktop = typeof window !== "undefined" ? window.fluxDesktop : null;

  const [railPanel, setRailPanel] = useState<RailPanel>("files");
  const [filesCollapsed, setFilesCollapsed] = useState(false);
  const [agentClosed, setAgentClosed] = useState(false);
  /* 右栏：与 Agent 的增量改码对话（每次指令 = 一次 DSH Run） */
  const [agentWidth, setAgentWidth] = useState<number>(readAgentWidth);
  const [agentTurns, setAgentTurns] = useState<AgentTurn[]>([]);
  const [agentDraft, setAgentDraft] = useState("");
  const [agentBusy, setAgentBusy] = useState(false);
  const [agentRunId, setAgentRunId] = useState<string | null>(null);
  const [agentError, setAgentError] = useState<string | null>(null);
  const [dsh, setDsh] = useState<DshStatus | null>(null);
  const agentSessionRef = useRef<string>("");
  const currentAgentScope = useRef(agentScope);
  const agentScrollRef = useRef<HTMLDivElement | null>(null);
  const [focusMode, setFocusMode] = useState(false);

  const isMobile = useMediaQuery(desktopMode ? "(max-width: 1000px)" : MOBILE_QUERY);
  /** ≤1280px 时右栏按固定紧凑宽度，忽略用户自定义宽度（避免把编辑器挤没） */
  const narrowIde = useMediaQuery("(max-width: 1280px)");
  /** 移动端侧栏抽屉：桌面下恒为 none（不生效） */
  const [mPanel, setMPanel] = useState<MobilePanel>("none");

  const [entries, setEntries] = useState<FileEntry[]>([]);
  const [treeRoot, setTreeRoot] = useState("");
  const [treeTruncated, setTreeTruncated] = useState(false);
  const [treeLoading, setTreeLoading] = useState(false);
  const [treeError, setTreeError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [search, setSearch] = useState("");
  const [replaceText, setReplaceText] = useState("");
  const [replaceBusy, setReplaceBusy] = useState(false);
  const [searchCaseSensitive, setSearchCaseSensitive] = useState(false);
  const [searchRegex, setSearchRegex] = useState(false);
  const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [revealLine, setRevealLine] = useState<{ path: string; line: number } | null>(null);
  /** 语言目录：路径 → languageId → 语言服务器（编辑器与状态栏都用它） */
  const [catalog, setCatalog] = useState<IdeCatalog | null>(null);
  const [lspState, setLspState] = useState<{ status: LspStatus; message?: string }>({ status: "idle" });

  const [openTabs, setOpenTabs] = useState<string[]>([]);
  const [recentFiles, setRecentFiles] = useState<string[]>(() => {
    try {
      const stored = JSON.parse(window.localStorage.getItem(LS_RECENT_FILES) ?? "[]");
      return Array.isArray(stored) ? stored.filter((item): item is string => typeof item === "string").slice(0, 20) : [];
    } catch {
      return [];
    }
  });
  const [activeTab, setActiveTab] = useState<string | null>(CHANGES_TAB);
  const [changesTabOpen, setChangesTabOpen] = useState(true);
  const [tabMenuOpen, setTabMenuOpen] = useState(false);
  /** 编辑器视图：split = 整文件（AI 新增绿 / 删除红）；unified = 只看改动片段的旧新对比 */
  const [codeView, setCodeView] = useState<"split" | "unified">("split");
  const [files, setFiles] = useState<Record<string, FileContent>>({});
  /** 未保存改动：编辑留在这里，⌘S 或「保存」按钮写回工作区（桌面端） */
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [fileBusy, setFileBusy] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const editorProject = useRef(projectId);
  const projectEditors = useRef(new Map<string | null, {
    openTabs: string[];
    activeTab: string | null;
    files: Record<string, FileContent>;
    edits: Record<string, string>;
    expanded: Set<string>;
  }>());
  const treeRequest = useRef(0);

  const [changes, setChanges] = useState<Change[]>([]);
  const [focusedChangeId, setFocusedChangeId] = useState<string | null>(null);
  const [focusedChange, setFocusedChange] = useState<Change | null>(null);
  const [changeLoading, setChangeLoading] = useState(false);
  const [changeError, setChangeError] = useState<string | null>(null);
  const [actionBusyId, setActionBusyId] = useState<string | null>(null);
  const [rollbackBusy, setRollbackBusy] = useState(false);

  const [gitStatus, setGitStatus] = useState<GitStatus | null>(null);
  const [gitError, setGitError] = useState<string | null>(null);
  const [commitMessage, setCommitMessage] = useState("");
  const [commitTouched, setCommitTouched] = useState(
    () => window.localStorage.getItem(LS_COMMIT_TOUCHED) === "1",
  );
  const [commitBusy, setCommitBusy] = useState(false);
  const [lastCommit, setLastCommit] = useState<GitCommit | null>(null);
  useEffect(() => {
    window.localStorage.setItem(LS_RECENT_FILES, JSON.stringify(recentFiles));
  }, [recentFiles]);

  const [agents, setAgents] = useState<AgentHandle[]>([]);
  const [task, setTask] = useState<Task | null>(null);
  const taskRequest = useRef(0);
  const [taskMessages, setTaskMessages] = useState<TaskMessage[]>([]);
  const [terminalProblems, setTerminalProblems] = useState<Problem[]>([]);
  const [terminalProblemsLoading, setTerminalProblemsLoading] = useState(false);
  const [terminalProblemsError, setTerminalProblemsError] = useState<string | null>(null);

  const [bottomTab, setBottomTab] = useState<BottomTab>(() => (desktopMode ? "terminal" : "flow"));
  const [bottomOpen, setBottomOpen] = useState(!desktopMode);
  const [bottomHeight, setBottomHeight] = useState(200);
  const [terminalVisited, setTerminalVisited] = useState(false);

  const [reviewId, setReviewId] = useState<string | null>(null);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewNote, setReviewNote] = useState("");
  const [reviewError, setReviewError] = useState<{ id: string; message: string } | null>(null);

  // 崩溃恢复挂起项（P0-1）：崩溃后被外部改动的内容不自动覆盖，挂在这里等用户决策
  const [recoveryItems, setRecoveryItems] = useState<RecoveryItem[]>([]);
  const [recoveryOpenId, setRecoveryOpenId] = useState<string | null>(null);
  const [recoveryBusy, setRecoveryBusy] = useState(false);

  useLayoutEffect(() => {
    if (!desktopMode || editorProject.current === projectId) return;
    projectEditors.current.set(editorProject.current, { openTabs, activeTab, files, edits, expanded });
    editorProject.current = projectId;
    const restored = projectEditors.current.get(projectId);
    setOpenTabs(restored?.openTabs ?? []);
    setActiveTab(restored ? restored.activeTab : CHANGES_TAB);
    setFiles(restored?.files ?? {});
    setEdits(restored?.edits ?? {});
    setExpanded(restored?.expanded ?? new Set());
    setEntries([]);
    setFileError(null);
    setFocusedChangeId(null);
  }, [desktopMode, projectId, openTabs, activeTab, files, edits, expanded]);

  /* ---------- 加载 ---------- */

  const loadProjects = useCallback(async () => {
    try {
      const list = await api.listProjects();
      setProjects(list);
      if (initializeProject && list[0]) initializeProject(list[0].id);
      else setProjectId((current) => current ?? list[0]?.id ?? null);
    } catch (error) {
      toast(errorMessage(error), "error");
    }
  }, [initializeProject]);

  const loadTree = useCallback(async (id: string | null) => {
    const request = ++treeRequest.current;
    if (!id) {
      setEntries([]);
      setTreeRoot("");
      setTreeLoading(false);
      return;
    }
    setTreeLoading(true);
    try {
      const page = await api.listFiles(id, { depth: MAX_DEPTH });
      if (request !== treeRequest.current) return;
      setEntries(page.entries);
      setTreeRoot(page.root);
      setTreeTruncated(page.truncated);
      setTreeError(null);
    } catch (error) {
      if (request !== treeRequest.current) return;
      setEntries([]);
      setTreeError(errorMessage(error));
    } finally {
      if (request === treeRequest.current) setTreeLoading(false);
    }
  }, []);

  /* 语言目录只加载一次：失败就当作「没有 LSP」，编辑器仍可高亮与编辑 */
  useEffect(() => {
    let alive = true;
    api
      .ideLanguages()
      .then((value) => {
        if (alive) setCatalog(value);
      })
      .catch(() => {
        if (alive) setCatalog(null);
      });
    return () => {
      alive = false;
    };
  }, []);

  const loadChanges = useCallback(async () => {
    try {
      setChanges(await api.listChanges());
    } catch (error) {
      toast(errorMessage(error), "error");
    }
  }, []);

  const loadRecovery = useCallback(async () => {
    try {
      setRecoveryItems(await api.listRecovery());
    } catch (error) {
      toast(errorMessage(error), "error");
    }
  }, []);

  const loadGit = useCallback(async () => {
    try {
      setGitStatus(await api.gitStatus());
      setGitError(null);
    } catch (error) {
      setGitStatus(null);
      setGitError(errorMessage(error));
    }
  }, []);

  const loadAgents = useCallback(async () => {
    try {
      setAgents(await api.listAgents());
    } catch (error) {
      toast(errorMessage(error), "error");
    }
  }, []);

  const loadTask = useCallback(async (id: string | null, quiet = false) => {
    const request = ++taskRequest.current;
    try {
      const latest = desktopMode
        ? (sharedTaskId ? await api.getTask(sharedTaskId) : null)
        : (await api.listTasks(id ? { projectId: id, limit: 1 } : { limit: 1 }))[0] ?? null;
      if (request !== taskRequest.current) return;
      setTask(latest);
      if (!latest) {
        setTaskMessages([]);
        return;
      }
      const page = await api.listTaskMessages(latest.id, { limit: 50 });
      if (request === taskRequest.current) setTaskMessages(page.items);
    } catch (error) {
      if (request !== taskRequest.current || quiet) return;
      setTask(null);
      setTaskMessages([]);
      toast(errorMessage(error), "error");
    }
  }, [desktopMode, sharedTaskId]);

  const loadTerminalProblems = useCallback(async () => {
    if (!treeRoot) {
      setTerminalProblems([]);
      setTerminalProblemsError(null);
      return;
    }
    setTerminalProblemsLoading(true);
    try {
      const root = treeRoot.replace(/[/\\]+$/, "");
      const sessions = (await api.listTerminalSessions())
        .filter((session) => session.kind === "agent")
        .filter((session) => session.workspace_root.replace(/[/\\]+$/, "") === root)
        .slice(0, 4);

      const sessionResults = await Promise.all(
        sessions.map(async (session) => {
          const after = Math.max(0, session.next_seq - 201);
          const events = await api.terminalEvents(session.id, after);
          const problems: Problem[] = [];
          let currentCommand: TerminalEvent["command"] = null;
          let currentProblemCount = 0;

          for (const event of events) {
            if (event.kind === "terminal.command.started") {
              currentCommand = event.command;
              currentProblemCount = 0;
              continue;
            }
            if (event.kind === "terminal.output" && event.chunk) {
              for (const rawLine of event.chunk.split(/\r?\n/)) {
                const diagnostic = parseTerminalDiagnosticLine(rawLine);
                if (!diagnostic) continue;
                currentProblemCount += 1;
                problems.push({
                  id: `terminal:${event.id}:${problems.length}`,
                  severity: diagnostic.severity,
                  source: terminalProblemSource(currentCommand),
                  message: diagnostic.message,
                  path: diagnostic.path,
                  line: diagnostic.line,
                });
                if (problems.length >= 120) break;
              }
            }
            if (event.kind === "terminal.command.failed") {
              if (currentProblemCount === 0) {
                problems.push({
                  id: `terminal-failed:${event.id}`,
                  severity: "error",
                  source: terminalProblemSource(currentCommand),
                  message: `命令失败（退出码 ${event.exit_code ?? "未知"}）：${currentCommand ?? "未知命令"}`,
                  path: null,
                  line: null,
                });
              }
              currentCommand = null;
              currentProblemCount = 0;
            } else if (event.kind === "terminal.command.finished") {
              currentCommand = null;
              currentProblemCount = 0;
            }
            if (problems.length >= 120) break;
          }
          return problems;
        }),
      );

      const seen = new Set<string>();
      const merged = sessionResults
        .flat()
        .filter((problem) => {
          const key = `${problem.severity}|${problem.path ?? ""}|${problem.line ?? ""}|${problem.message}`;
          if (seen.has(key)) return false;
          seen.add(key);
          return true;
        })
        .slice(0, 120);
      setTerminalProblems(merged);
      setTerminalProblemsError(null);
    } catch (error) {
      setTerminalProblems([]);
      setTerminalProblemsError(errorMessage(error));
    } finally {
      setTerminalProblemsLoading(false);
    }
  }, [treeRoot]);

  useEffect(() => {
    if (bottomTab === "problems") void loadTerminalProblems();
  }, [bottomTab, loadTerminalProblems]);

  useEffect(() => {
    if (bottomTab !== "problems") return;
    const timer = window.setInterval(() => {
      void loadTerminalProblems();
    }, 8000);
    return () => window.clearInterval(timer);
  }, [bottomTab, loadTerminalProblems]);

  useEffect(() => {
    void loadProjects();
    void loadChanges();
    void loadRecovery();
    void loadGit();
    void loadAgents();
  }, [loadProjects, loadChanges, loadRecovery, loadGit, loadAgents]);

  useEffect(() => {
    void loadTree(projectId);
  }, [projectId, loadTree]);

  useEffect(() => {
    if (!active && desktopMode) return;
    setTaskMessages([]);
    void loadTask(projectId);
  }, [active, desktopMode, projectId, loadTask]);

  useEffect(() => {
    if (!active || !desktopMode) return;
    void loadChanges();
    const refresh = () => {
      void loadChanges();
      void loadTask(projectId);
      void loadGit();
    };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [active, desktopMode, loadChanges, loadGit, loadTask, projectId]);

  useEffect(() => {
    if (!active || !sharedTaskId) return;
    let alive = true;
    let refreshTimer: number | undefined;
    const refresh = () => {
      if (!alive || refreshTimer !== undefined) return;
      refreshTimer = window.setTimeout(() => {
        refreshTimer = undefined;
        void api.listChanges().then((next) => { if (alive) setChanges(next); }).catch(() => undefined);
        void loadTask(projectId, true);
      }, 200);
    };
    // 流式增量（assistant_delta / run_event）由 StreamTimeline 自己消费；
    // 其它事件（消息落库、Run 收尾）才需要重拉数据。
    taskRefreshRef.current = refresh;
    refresh();
    return () => {
      alive = false;
      if (taskRefreshRef.current === refresh) taskRefreshRef.current = null;
      window.clearTimeout(refreshTimer);
    };
  }, [active, sharedTaskId, loadTask, projectId]);

  // 实时工作流：思考 / 命令 / stdout / 正文走同一条时间线，底部是 Working 状态行
  const { snapshot: stream, stop: stopStream, settle: settleStream, reset: resetStream } = useTaskStream(
    active && sharedTaskId ? sharedTaskId : null,
    {
      onEvent: (type) => {
        if (type !== "assistant_delta" && type !== "run_event") taskRefreshRef.current?.();
      },
    },
  );
  const [stopBusy, setStopBusy] = useState(false);
  const runningTaskStatus = task?.status === "running" || task?.status === "waiting_for_user_decision";
  /** 停止本轮：Esc / 状态行按钮都走这里；先收起时间线，再请求后端取消 */
  const stopStreamRun = useCallback(async () => {
    if (stopBusy) return;
    stopStream();
    // 只有任务真的还在跑才请求取消：终态任务的 cancel 会被后端 409 拒绝
    if (!sharedTaskId || !runningTaskStatus) return;
    setStopBusy(true);
    try {
      await api.cancelTask(sharedTaskId);
      toast("已停止本轮执行");
      await loadTask(projectId, true);
    } catch (error) {
      toast(errorMessage(error), "error");
    } finally {
      setStopBusy(false);
    }
  }, [stopBusy, stopStream, sharedTaskId, runningTaskStatus, loadTask, projectId]);
  const streamLive = stream.live;
  const taskStatus = task?.status;
  // 还没有任何增量时也显示 Working 状态行（刷新页面后仍在执行的任务）
  const visibleStream = useMemo(
    () => (sharedTaskId ? ensureRunningSnapshot(stream, runningTaskStatus) : stream),
    [stream, sharedTaskId, runningTaskStatus],
  );
  useEffect(() => {
    if (!streamLive || !taskStatus) return;
    if (taskStatus === "completed" || taskStatus === "failed" || taskStatus === "cancelled") {
      settleStream(taskStatus);
    }
  }, [streamLive, taskStatus, settleStream]);

  useEffect(() => {
    const refreshExplorer = () => {
      setEntries([]);
      setFiles({});
      setOpenTabs([]);
      setActiveTab(CHANGES_TAB);
      setExpanded(new Set());
      setFileError(null);
      void loadTree(projectId);
      void loadGit();
    };
    window.addEventListener("flux:explorer-refresh", refreshExplorer);
    const unsubscribe = desktop?.onWorkspaceChanged?.(() => {
      projectEditors.current.clear();
      setEdits({});
      setFocusedChangeId(null);
      refreshExplorer();
      void loadChanges();
    });
    return () => {
      window.removeEventListener("flux:explorer-refresh", refreshExplorer);
      unsubscribe?.();
    };
  }, [desktop, projectId, loadTree, loadGit, loadChanges]);

  /* ---------- 视图状态（与设计稿同一套 body 类） ---------- */

  useEffect(() => {
    if (!active) return;
    const body = document.body;
    body.classList.toggle("files-collapsed", filesCollapsed);
    body.classList.toggle("agent-closed", agentClosed);
    body.classList.toggle("bottom-closed", !bottomOpen);
    body.classList.toggle("focus-mode", focusMode);
    body.classList.toggle("m-files-open", isMobile && mPanel === "files");
    body.classList.toggle("m-agent-open", isMobile && mPanel === "agent");
    return () => {
      body.classList.remove(
        "files-collapsed",
        "agent-closed",
        "bottom-closed",
        "focus-mode",
        "m-files-open",
        "m-agent-open",
      );
    };
  }, [active, filesCollapsed, agentClosed, bottomOpen, focusMode, isMobile, mPanel]);

  // 从移动端宽度回到桌面时收起抽屉，避免残留状态
  useEffect(() => {
    if (!isMobile) setMPanel("none");
  }, [isMobile]);

  const toggleFocus = useCallback(() => {
    const next = !focusMode;
    setFocusMode(next);
    toast(next ? "已进入专注模式：隐藏所有面板，只保留编辑器（⌘\\ 退出）" : "已退出专注模式");
  }, [focusMode]);

  const toggleFiles = useCallback(() => {
    if (isMobile) {
      setRailPanel("files");
      setFilesCollapsed(false);
      setMPanel((panel) => panel === "files" ? "none" : "files");
      return;
    }
    const next = !filesCollapsed;
    setFilesCollapsed(next);
    toast(next ? "已折叠文件资源管理器（⌘B 恢复）" : "已展开文件资源管理器");
  }, [filesCollapsed, isMobile]);

  const toggleBottom = useCallback(() => {
    const next = !bottomOpen;
    if (next && bottomTab === "terminal") setTerminalVisited(true);
    setBottomOpen(next);
    toast(next ? "已展开底部面板" : "已收起底部面板（⌘J 恢复）");
  }, [bottomOpen, bottomTab]);

  const toggleAgent = useCallback(() => {
    if (isMobile) {
      setAgentClosed(false);
      setMPanel((panel) => panel === "agent" ? "none" : "agent");
      return;
    }
    const next = !agentClosed;
    setAgentClosed(next);
    toast(next ? "已收起 Agent 面板" : "已展开 Agent 面板");
  }, [agentClosed, isMobile]);

  const syncIdeLayout = desktopWorkspace?.syncIdeLayout;
  const bindIdeActions = desktopWorkspace?.bindIdeActions;
  useEffect(() => {
    if (!syncIdeLayout) return;
    syncIdeLayout({
      leftOpen: !focusMode && (isMobile ? mPanel === "files" : !filesCollapsed),
      bottomOpen: !focusMode && bottomOpen,
      agentOpen: !focusMode && (isMobile ? mPanel === "agent" : !agentClosed),
    });
  }, [syncIdeLayout, focusMode, isMobile, mPanel, filesCollapsed, bottomOpen, agentClosed]);
  useEffect(() => {
    if (!bindIdeActions || !active) return;
    bindIdeActions({ toggleLeft: toggleFiles, toggleBottom, toggleAgent });
    return () => bindIdeActions(null);
  }, [bindIdeActions, active, toggleFiles, toggleBottom, toggleAgent]);

  /* ---------- 文件与标签 ---------- */

  const openFile = useCallback((path: string) => {
    setOpenTabs((prev) => (prev.includes(path) ? prev : [...prev, path]));
    setActiveTab(path);
    setRecentFiles((prev) => [path, ...prev.filter((item) => item !== path)].slice(0, 20));
  }, []);

  const openFileAtLine = useCallback(
    (path: string, line: number) => {
      openFile(path);
      setRevealLine({ path, line });
    },
    [openFile],
  );

  const replaceAllSearch = useCallback(async () => {
    const queryText = search.trim();
    if (!queryText || !projectId) return;
    if (!desktop?.isDesktop) {
      toast("全部替换需要使用 Flux 桌面版", "error");
      return;
    }
    if (!window.confirm(`确定在当前 Workspace 中替换所有匹配「${queryText}」的内容吗？此操作会直接修改本地文件。`)) return;
    setReplaceBusy(true);
    try {
      const result = await api.replaceWorkspaceSearch(projectId, queryText, replaceText, {
        caseSensitive: searchCaseSensitive,
        regex: searchRegex,
      });
      toast(`已替换 ${result.replacements} 处，修改 ${result.files.length} 个文件`);
      setFiles({});
      setOpenTabs([]);
      setActiveTab(CHANGES_TAB);
      await loadTree(projectId);
      await loadGit();
      setSearch("");
      setReplaceText("");
    } catch (error) {
      toast(errorMessage(error), "error");
    } finally {
      setReplaceBusy(false);
    }
  }, [desktop, loadGit, loadTree, projectId, replaceText, search, searchCaseSensitive, searchRegex]);

  const closeTab = useCallback(
    (key: string) => {
      if (key === CHANGES_TAB) {
        setChangesTabOpen(false);
        setActiveTab((current) => (current === CHANGES_TAB ? (openTabs[0] ?? null) : current));
        return;
      }
      const index = openTabs.indexOf(key);
      const next = openTabs.filter((item) => item !== key);
      setOpenTabs(next);
      if (activeTab === key) setActiveTab(next[index] ?? next[index - 1] ?? (changesTabOpen ? CHANGES_TAB : null));
    },
    [openTabs, activeTab, changesTabOpen],
  );

  const closeActiveTab = useCallback(() => {
    if (!activeTab) return;
    closeTab(activeTab);
  }, [activeTab, closeTab]);

  const quickOpenItems = useMemo(() => {
    const keyword = quickOpenQuery.trim().toLowerCase();
    const filesFromTree = entries.filter((entry) => entry.kind === "file").map((entry) => entry.path);
    const candidates = [...new Set([...recentFiles, ...filesFromTree])];
    const filtered = keyword
      ? candidates.filter((path) => path.toLowerCase().includes(keyword))
      : candidates;
    return filtered.slice(0, 60);
  }, [entries, quickOpenQuery, recentFiles]);
  // 打开文件时按需读取内容（只读）
  useEffect(() => {
    if (!activeTab || activeTab === CHANGES_TAB || !projectId) return;
    if (files[activeTab]) return;
    let alive = true;
    setFileBusy(true);
    setFileError(null);
    api
      .readFile(projectId, activeTab)
      .then((content) => {
        if (!alive) return;
        setFiles((prev) => ({ ...prev, [activeTab]: content }));
      })
      .catch((error) => {
        if (!alive) return;
        setFileError(errorMessage(error));
      })
      .finally(() => {
        if (alive) setFileBusy(false);
      });
    return () => {
      alive = false;
    };
  }, [activeTab, projectId, files]);

  const toggleDir = useCallback(
    async (path: string) => {
      const wasOpen = expanded.has(path);
      setExpanded((prev) => {
        const next = new Set(prev);
        if (next.has(path)) next.delete(path);
        else next.add(path);
        return next;
      });
      if (wasOpen || !projectId) return;
      const known = entries.some((entry) => entry.path.startsWith(`${path}/`));
      if (known) return;
      try {
        // 展开更深一层：后端最多支持 4 层，超出部分靠这里按目录补拉
        const page = await api.listFiles(projectId, { path, depth: MAX_DEPTH });
        setEntries((prev) => mergeEntries(prev, page.entries));
      } catch (error) {
        toast(errorMessage(error), "error");
      }
    },
    [expanded, entries, projectId],
  );

  /* ---------- 变更操作 ---------- */

  const workspaceChanges = useMemo(
    () => desktopMode && projectId ? changes.filter((change) => !change.project_id || change.project_id === projectId) : changes,
    [desktopMode, projectId, changes],
  );
  const changeByPath = useMemo(() => {
    const map = new Map<string, Change>();
    for (const change of workspaceChanges) {
      const current = map.get(change.file_path);
      if (!current || (current.status !== "pending" && change.status === "pending")) {
        map.set(change.file_path, change);
      }
    }
    return map;
  }, [workspaceChanges]);

  const pendingChanges = useMemo(() => workspaceChanges.filter(isReviewableChange), [workspaceChanges]);
  const appliedChanges = useMemo(() => workspaceChanges.filter((change) => change.status === "applied"), [workspaceChanges]);
  const failedChanges = useMemo(() => workspaceChanges.filter((change) => change.status === "failed"), [workspaceChanges]);

  const problems = useMemo<Problem[]>(() => {
    const items: Problem[] = [...terminalProblems];
    for (const change of failedChanges) {
      const location = parseProblemLocation(change.apply_error ?? "");
      items.push({
        id: `apply:${change.id}`,
        severity: "error",
        source: "Apply",
        message: failureSummary(change.apply_error ?? "落盘失败"),
        path: location.path ?? change.file_path,
        line: location.line,
        changeId: change.id,
      });
    }
    for (const item of recoveryItems) {
      items.push({
        id: `recovery:${item.change_id}`,
        severity: "warning",
        source: "Recovery",
        message: item.note,
        path: item.file_path,
        line: null,
      });
    }
    return items;
  }, [failedChanges, recoveryItems, terminalProblems]);
  const reviewChange = useMemo(
    () => changes.find((change) => change.id === reviewId) ?? (focusedChange?.id === reviewId ? focusedChange : null),
    [changes, focusedChange, reviewId],
  );
  const openChanges = useMemo(
    () => [...pendingChanges, ...failedChanges, ...workspaceChanges.filter((c) => c.status !== "pending" && c.status !== "failed")],
    [workspaceChanges, pendingChanges, failedChanges],
  );
  const knownChange = changes.find((change) => change.id === focusedChangeId);
  const exactChange = knownChange ?? (focusedChange?.id === focusedChangeId ? focusedChange : null);
  const editorChanges = focusedChangeId ? (exactChange ? [exactChange] : []) : openChanges;

  useEffect(() => {
    if (!focusedChangeId || knownChange) return;
    let activeRequest = true;
    setChangeLoading(true);
    setChangeError(null);
    void api.getChange(focusedChangeId)
      .then((change) => { if (activeRequest) setFocusedChange(change); })
      .catch((error) => { if (activeRequest) setChangeError(errorMessage(error)); })
      .finally(() => { if (activeRequest) setChangeLoading(false); });
    return () => { activeRequest = false; };
  }, [focusedChangeId, knownChange]);

  const runChangeAction = useCallback(
    async (change: Change, action: "apply" | "reject", reason: string | null = null) => {
      setActionBusyId(change.id);
      setReviewError(null);
      try {
        if (action === "apply") {
          const [applied] = await api.apply([change.id]);
          toast(`已落盘 ${change.file_path}${applied?.verification ? ` · ${verificationLabel(applied)}` : ""}`);
        } else {
          await api.reject([change.id], reason);
          toast(`已退回 ${change.file_path}`);
        }
        setReviewId(null);
      } catch (error) {
        const message = errorMessage(error);
        setReviewError({ id: change.id, message });
        if (error instanceof ApiError && error.code === "apply_failed") setReviewId(null);
      }
      await loadChanges();
      await loadGit();
      setActionBusyId(null);
      if (action === "apply") {
        // 落盘后文件内容变了，编辑器缓存里的旧内容要丢掉
        setFiles((prev) => {
          const next = { ...prev };
          delete next[change.file_path];
          return next;
        });
      }
    },
    [loadChanges, loadGit],
  );

  const openReview = (change: Change) => {
    setReviewNote("");
    setReviewId(change.id);
  };

  /* ---------- P1-2 回滚（单条 / 最近一次 Apply） ---------- */

  /** 落盘/回滚都改了磁盘内容：丢掉编辑器缓存里的旧内容，避免显示过期文本 */
  const dropFileCache = useCallback((path: string) => {
    setFiles((prev) => {
      const next = { ...prev };
      delete next[path];
      return next;
    });
  }, []);

  const runRollback = useCallback(
    async (change: Change) => {
      setActionBusyId(change.id);
      try {
        await api.rollbackChange(change.id);
        toast(`已回滚 ${change.file_path} · 工作区恢复为落盘前内容（Flux 不自动提交 git）`);
        dropFileCache(change.file_path);
        setReviewId(null);
        await loadChanges();
        await loadGit();
      } catch (error) {
        toast(errorMessage(error), "error");
      }
      setActionBusyId(null);
    },
    [dropFileCache, loadChanges, loadGit],
  );

  const rollbackLast = useCallback(async () => {
    setRollbackBusy(true);
    try {
      const batches = await api.listRollbackableBatches();
      const batch = batches[0];
      if (!batch) {
        toast("没有可回滚的落盘记录：最近一次 Apply 已回滚，或还没有落盘过", "error");
        return;
      }
      await api.rollbackBatch(batch.id);
      toast(`已回滚最近一次落盘（${batch.change_ids.length} 个文件）· Flux 不自动提交 git`);
      setFiles({}); // 多个文件可能都被改回，直接清空编辑器缓存
      await loadChanges();
      await loadGit();
    } catch (error) {
      toast(errorMessage(error), "error");
    } finally {
      setRollbackBusy(false);
    }
  }, [loadChanges, loadGit]);

  /* ---------- 崩溃恢复的人工决策（P0-1） ---------- */

  const recoveryItem = useMemo(
    () => recoveryItems.find((item) => item.change_id === recoveryOpenId) ?? null,
    [recoveryItems, recoveryOpenId],
  );

  const resolveRecovery = useCallback(
    async (item: RecoveryItem, action: "cover" | "keep") => {
      setRecoveryBusy(true);
      try {
        await api.resolveRecovery(item.change_id, action);
        toast(
          action === "cover"
            ? `已用备份覆盖还原 ${item.file_path}`
            : `已保持现状 ${item.file_path} · 该提案作废`,
        );
        setRecoveryOpenId(null);
        if (action === "cover") {
          // 覆盖改了磁盘内容，编辑器缓存里的旧内容要丢掉
          setFiles((prev) => {
            const next = { ...prev };
            delete next[item.file_path];
            return next;
          });
        }
        await loadRecovery();
        await loadChanges();
        await loadGit();
      } catch (error) {
        toast(errorMessage(error), "error");
      }
      setRecoveryBusy(false);
    },
    [loadChanges, loadGit, loadRecovery],
  );

  /* ---------- Git ---------- */

  // 变更一旦 applied 就会一直保留该状态，所以「还能提交什么」必须以工作区为准：
  // git status 里仍有改动的路径才算未提交（提交后工作区变干净，自动从集合里消失）
  const dirtyPaths = useMemo(
    () => new Set((gitStatus?.files ?? []).map((file) => file.path)),
    [gitStatus],
  );
  const committableChanges = useMemo(
    () => appliedChanges.filter((change) => dirtyPaths.has(change.file_path)),
    [appliedChanges, dirtyPaths],
  );
  // 同一路径可能有多条已落盘变更，按路径去重并保留最新一条，提交说明才不会重复旧摘要
  const committablePaths = useMemo(() => {
    const latest = new Map<string, Change>();
    for (const change of committableChanges) latest.set(change.file_path, change);
    return [...latest.values()];
  }, [committableChanges]);

  const defaultCommitMessage = useMemo(() => {
    if (committablePaths.length === 0) return "";
    const newest = committablePaths.at(-1);
    if (!newest) return "";
    const headline = newest.summary?.trim();
    const subject = headline
      ? `feat: ${headline}`
      : `feat: 应用 AI 变更（${committablePaths.length} 个文件）`;
    return [subject, "", ...committablePaths.map((change) => `- ${change.file_path}`)].join("\n");
  }, [committablePaths]);

  useEffect(() => {
    if (!commitTouched) setCommitMessage(defaultCommitMessage);
  }, [defaultCommitMessage, commitTouched]);

  const handleCommit = useCallback(async () => {
    const message = commitMessage.trim();
    if (!message || committableChanges.length === 0) return;
    setCommitBusy(true);
    try {
      const commit = await api.gitCommit({
        message,
        change_ids: committableChanges.map((change) => change.id),
      });
      setLastCommit(commit);
      setCommitTouched(false);
      window.localStorage.removeItem(LS_COMMIT_TOUCHED);
      toast(`已提交 ${commit.short_sha} · ${commit.files.length} 个文件`);
      await loadGit();
      await loadChanges();
    } catch (error) {
      toast(errorMessage(error), "error");
    } finally {
      setCommitBusy(false);
    }
  }, [commitMessage, committableChanges, loadGit, loadChanges]);

  const stagedFiles = useMemo(
    () => (gitStatus?.files ?? []).filter((file) => file.staged),
    [gitStatus],
  );
  const unstagedFiles = useMemo(
    () => (gitStatus?.files ?? []).filter((file) => !file.staged || file.worktree_status.trim() !== ""),
    [gitStatus],
  );

  const stageGitPaths = useCallback(
    async (paths: string[], stage: boolean) => {
      if (paths.length === 0) return;
      try {
        const next = stage ? await api.gitStage(paths) : await api.gitUnstage(paths);
        setGitStatus(next);
        toast((stage ? "已暂存 " : "已取消暂存 ") + paths.length + " 个文件");
      } catch (error) {
        toast(errorMessage(error), "error");
      }
    },
    [],
  );

  const handleCommitStaged = useCallback(async () => {
    const message = commitMessage.trim();
    if (!message || stagedFiles.length === 0) return;
    setCommitBusy(true);
    try {
      const commit = await api.gitCommit({ message, change_ids: [], paths: [] });
      setLastCommit(commit);
      setCommitTouched(false);
      window.localStorage.removeItem(LS_COMMIT_TOUCHED);
      toast("已提交暂存区 " + commit.short_sha + " · " + commit.files.length + " 个文件");
      await loadGit();
      await loadChanges();
    } catch (error) {
      toast(errorMessage(error), "error");
    } finally {
      setCommitBusy(false);
    }
  }, [commitMessage, loadChanges, loadGit, stagedFiles]);
  /* ---------- 意图与快捷键 ---------- */

  const showBottom = useCallback(
    (tab: BottomTab) => {
      if (tab === "terminal") setTerminalVisited(true);
      setBottomOpen(true);
      setBottomTab(tab);
    },
    [],
  );

  const openRail = (panel: RailPanel) => {
    const alreadyOpen = railPanel === panel && (isMobile ? mPanel === "files" : !filesCollapsed);
    setRailPanel(panel);
    setFilesCollapsed(alreadyOpen && !isMobile);
    if (isMobile) setMPanel(alreadyOpen ? "none" : "files");
  };
  const openChange = (changeId: string) => {
    setFocusedChangeId(changeId);
    setChangesTabOpen(true);
    setActiveTab(CHANGES_TAB);
    if (isMobile) setMPanel("none");
  };

  const intentRef = useRef<(intent: IdeIntent) => void>(() => undefined);
  intentRef.current = (intent) => {
    if (intent === "focus") toggleFocus();
    else if (intent === "quick-open") {
      setQuickOpen(true);
      setQuickOpenQuery("");
    } else if (intent === "files") {
      // 移动端没有独立图标栏，面板按钮统一改走抽屉
      if (isMobile) {
        setRailPanel("files");
        setFilesCollapsed(false);
        setMPanel((prev) => (prev === "files" ? "none" : "files"));
        return;
      }
      toggleFiles();
    } else if (intent === "search" || intent === "debug" || intent === "ext") {
      setRailPanel(intent);
      setFilesCollapsed(false);
      if (isMobile) setMPanel("files");
    } else if (intent === "bottom") toggleBottom();
    else if (intent === "agent") toggleAgent();
    else if (intent === "git") {
      setRailPanel("git");
      setFilesCollapsed(false);
      if (isMobile) setMPanel("files");
      void loadGit();
    } else if (intent === "changes") {
      setFocusedChangeId(null);
      setChangesTabOpen(true);
      setActiveTab(CHANGES_TAB);
    } else if (intent === "problems") {
      showBottom("problems");
    } else if (intent === "terminal") {
      showBottom("terminal");
    } else if (typeof intent === "object" && intent.kind === "open-change") {
      openChange(intent.changeId);
    } else if (typeof intent === "object" && intent.kind === "open-file") {
      openFile(intent.path);
    }
  };

  useEffect(() => {
    if (!active) return;
    setIdeIntentHandler((intent) => intentRef.current(intent));
    return () => setIdeIntentHandler(null);
  }, [active]);

  useEffect(() => {
    if (!active) return;
    const openTerminal = () => showBottom("terminal");
    window.addEventListener("flux:open-human-terminal", openTerminal);
    return () => window.removeEventListener("flux:open-human-terminal", openTerminal);
  }, [active, showBottom]);

  useEffect(() => {
    if (!active) return;
    const onKey = (event: KeyboardEvent) => {
      const mod = event.metaKey || event.ctrlKey;
      const key = event.key.toLowerCase();
      if (mod && key === "b") {
        event.preventDefault();
        toggleFiles();
        return;
      }
      if (mod && key === "j") {
        event.preventDefault();
        toggleBottom();
        return;
      }
      if (mod && event.code === "Backquote") {
        event.preventDefault();
        if (bottomOpen && bottomTab === "terminal") setBottomOpen(false);
        else showBottom("terminal");
        return;
      }
      if (mod && event.key === "\\") {
        event.preventDefault();
        toggleFocus();
        return;
      }
      if (mod && key === "p") {
        event.preventDefault();
        setQuickOpen(true);
        setQuickOpenQuery("");
        return;
      }
      if (mod && key === "w") {
        event.preventDefault();
        closeActiveTab();
        return;
      }
      if (event.key === "Escape") {
        if (reviewId) setReviewId(null);
        else if (projectOpen) setProjectOpen(false);
        else if (mPanel !== "none") setMPanel("none");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, bottomOpen, bottomTab, closeActiveTab, mPanel, showBottom, toggleFiles, toggleBottom, toggleFocus, reviewId, projectOpen]);

  /* ---------- 底部面板拖动调高 ---------- */

  const onResizerDown = useCallback(
    (event: ReactMouseEvent) => {
      event.preventDefault();
      const startY = event.clientY;
      const startHeight = bottomHeight;
      document.body.style.userSelect = "none";
      const onMove = (move: MouseEvent) => {
        const next = Math.max(90, Math.min(startHeight + (startY - move.clientY), window.innerHeight * 0.6));
        setBottomHeight(next);
      };
      const onUp = () => {
        document.body.style.userSelect = "";
        document.removeEventListener("mousemove", onMove);
        document.removeEventListener("mouseup", onUp);
      };
      document.addEventListener("mousemove", onMove);
      document.addEventListener("mouseup", onUp);
    },
    [bottomHeight],
  );

  /* ---------- 右栏 Agent 对话：一次指令 = 一次 DSH Run（增量改码） ---------- */

  /** DSH 运行时是否可用：不可用时右栏只提示、不下发指令 */
  const dshReady = Boolean(dsh?.enabled);

  useEffect(() => {
    let alive = true;
    void api.dshStatus()
      .then((data) => { if (alive) setDsh(data); })
      .catch(() => { if (alive) setDsh(null); });
    return () => { alive = false; };
  }, []);

  /* 切换项目：读回该项目的对话与上次会话 id（会话 id 复用即同一会话） */
  useEffect(() => {
    currentAgentScope.current = agentScope;
    const storedTurns = readAgentChat(agentScope);
    const activeRun = storedTurns.slice().reverse().find((turn) => turn.status === "running" && turn.runId)?.runId ?? null;
    setAgentTurns(storedTurns);
    agentSessionRef.current = window.localStorage.getItem(agentSessionKey(agentScope)) ?? "";
    setAgentDraft("");
    setAgentError(null);
    setAgentBusy(Boolean(activeRun));
    setAgentRunId(activeRun);
  }, [agentScope]);

  /* 对话与面板宽度就地留存（只留最近 40 条，避免 localStorage 无限增长） */
  useEffect(() => {
    if (currentAgentScope.current === agentScope) window.localStorage.setItem(agentChatKey(agentScope), JSON.stringify(agentTurns.slice(-40)));
  }, [agentTurns]);

  const [taskSending, setTaskSending] = useState(false);
  const boundTask = taskBound && task?.id === sharedTaskId ? task : null;
  const taskAgent = boundTask ? agents.find((candidate) => candidate.id === boundTask.agent_id) : null;
  const agentInputReady = taskBound ? Boolean(boundTask && !taskSending) : dshReady && !agentBusy;
  const { mode: boundPermission, busy: boundPermissionBusy, change: changeBoundPermission } = useTaskPermissionMode({
    taskId: boundTask?.id ?? null,
    taskPermissionMode: boundTask?.permission_mode,
    defaultMode: prefs.permissionMode,
    onTaskUpdated: () => { void loadTask(projectId, true); },
    onError: (reason) => setAgentError(errorMessage(reason)),
  });
  const agentModelGroups = useMemo(() => {
    const groups = new Map<string, { value: string; label: string }[]>();
    const choices = [
      ...(agentModelChoices?.models ?? []).map((model) => ({ value: model, label: model, group: "Agent 自有订阅" })),
      ...(agentModelChoices?.key_models ?? []).map((item) => ({ value: item.key_id + "::" + item.model, label: item.model + " · " + item.provider_title, group: item.key_name })),
    ];
    for (const choice of choices) {
      const bucket = groups.get(choice.group) ?? [];
      bucket.push({ value: choice.value, label: choice.label });
      groups.set(choice.group, bucket);
    }
    return [...groups.entries()];
  }, [agentModelChoices]);
  useEffect(() => {
    if (!dshReady) return;
    let alive = true;
    void api.getDshModels().then((models) => { if (alive) setAgentModelChoices(models); }).catch(() => undefined);
    return () => { alive = false; };
  }, [dshReady]);
  const changeAgentPermission = useCallback((next: PermissionMode) => {
    setAgentPermission(next);
    window.localStorage.setItem("flux.ide.agent.permission", next);
  }, []);

  useEffect(() => {
    window.localStorage.setItem(LS_AGENT_WIDTH, String(agentWidth));
  }, [agentWidth]);

  /* 新消息自动贴底 */
  useEffect(() => {
    const node = agentScrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [agentTurns, taskMessages]);

  /** 已绑定任务继续原会话，未绑定任务时下发增量 DSH 指令。 */
  const sendAgentInstruction = useCallback(async () => {
    setAgentError(null);
    const text = agentDraft.trim();
    if (!text || !agentInputReady) return;
    if (agentAttachments.some((item) => !item.id)) {
      setAgentError("附件仍在上传，请完成后再发送；失败附件可先移除。");
      return;
    }
    const attachmentIds = agentAttachments.filter((item) => item.id).map((item) => item.id);
    if (boundTask) {
      setTaskSending(true);
      setAgentError(null);
      // 新一轮开始：先清掉上一轮的过程行，避免旧时间线残留在新消息下面
      resetStream();
      try {
        const terminal = ["completed", "failed", "cancelled"].includes(boundTask.status);
        const authorization = await builtin.authorizeTask(boundTask);
        const paid = authorization
          ? {
            grantId: authorization.grantId,
            clientMessageId: authorization.clientMessageId,
            selectionRevision: boundTask.selection_revision ?? 1,
          }
          : undefined;
        if (terminal) {
          await api.continueTask(boundTask.id, text, undefined, paid, attachmentIds);
        } else {
          await api.sendTaskMessage(boundTask.id, text, paid, attachmentIds);
        }
        if (currentAgentScope.current === agentScope) {
          setAgentDraft((current) => current === agentDraft ? "" : current);
          setAgentAttachments([]);
          await loadTask(projectId, true);
        }
      } catch (error) {
        if (currentAgentScope.current === agentScope) setAgentError(errorMessage(error));
      } finally {
        setTaskSending(false);
      }
      return;
    }
    if (!dshReady) {
      toast("DSH 运行时未启用，无法下发指令");
      return;
    }
    const stamp = Date.now();
    const replyId = `a-${stamp}`;
    setAgentTurns((prev) => [
      ...prev,
      { id: `u-${stamp}`, role: "user", text, status: "done" },
      { id: replyId, role: "agent", text: "", status: "running" },
    ]);
    setAgentDraft("");
    setAgentError(null);
    setAgentBusy(true);
    try {
      const paidModel = builtin.selectedOffer;
      const authorization = paidModel ? await builtin.authorize() : null;
      const [keyId, model] = agentModel.includes("::") ? agentModel.split("::", 2) : [null, agentModel];
      const run = await api.startDshRun(
        text,
        agentSessionRef.current || undefined,
        undefined,
        paidModel?.model ?? (model || undefined),
        paidModel ? null : (keyId || null),
        agentPermission,
        undefined,
        sharedTaskId,
        authorization && paidModel ? {
          grantId: authorization.grantId,
          clientMessageId: authorization.clientMessageId,
          model: paidModel.model,
          offerId: paidModel.offerId,
          priceVersion: paidModel.priceVersion,
          selectionRevision: 1,
        } : undefined,
        attachmentIds,
      );
      setAgentAttachments([]);
      window.localStorage.setItem(agentSessionKey(agentScope), run.session_id);
      if (currentAgentScope.current !== agentScope) {
        const turns = readAgentChat(agentScope).map((turn) => (turn.id === replyId ? { ...turn, runId: run.run_id } : turn));
        window.localStorage.setItem(agentChatKey(agentScope), JSON.stringify(turns.slice(-40)));
        return;
      }
      agentSessionRef.current = run.session_id;
      setAgentRunId(run.run_id);
      setAgentTurns((prev) => prev.map((turn) => (turn.id === replyId ? { ...turn, runId: run.run_id } : turn)));
    } catch (error) {
      const message = error instanceof ApiError ? error.message : "指令下发失败";
      if (currentAgentScope.current !== agentScope) {
        const turns = readAgentChat(agentScope).map((turn) => (turn.id === replyId ? { ...turn, text: message, status: "failed" } : turn));
        window.localStorage.setItem(agentChatKey(agentScope), JSON.stringify(turns.slice(-40)));
        return;
      }
      setAgentError(message);
      setAgentBusy(false);
      setAgentTurns((prev) => prev.map((turn) => (turn.id === replyId ? { ...turn, text: message, status: "failed" } : turn)));
    }
  }, [agentInputReady, agentDraft, agentAttachments, agentModel, agentPermission, agentScope, boundTask, builtin, dshReady, sharedTaskId, loadTask, projectId, resetStream]);

  /** 停止当前 Run（进程树清干净才返回，见后端 interrupt 契约） */
  const stopAgentRun = useCallback(async () => {
    if (!agentRunId) return;
    try {
      await api.interruptDshRun(agentRunId);
      toast("已请求停止当前 Run");
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "停止失败");
    }
  }, [agentRunId]);

  const clearAgentChat = useCallback(() => {
    setAgentTurns([]);
    setAgentError(null);
  }, []);

  /** 拖右栏左边缘调整 Agent 面板宽度（普通流内的独立兄弟元素，避免热区被相邻元素截获） */
  const onAgentResizeDown = useCallback(
    (event: ReactMouseEvent) => {
      event.preventDefault();
      const startX = event.clientX;
      const startWidth = agentWidth;
      document.body.style.userSelect = "none";
      const onMove = (move: MouseEvent) => {
        const next = Math.max(AGENT_W_MIN, Math.min(startWidth + (startX - move.clientX), AGENT_W_MAX));
        setAgentWidth(next);
      };
      const onUp = () => {
        document.body.style.userSelect = "";
        document.removeEventListener("mousemove", onMove);
        document.removeEventListener("mouseup", onUp);
      };
      document.addEventListener("mousemove", onMove);
      document.addEventListener("mouseup", onUp);
    },
    [agentWidth],
  );

  /* 轮询当前 Run：进度写在对话里；终态后刷新变更与任务，新提案立刻出现在「变更」面板 */
  useEffect(() => {
    if (!agentRunId) return;
    let alive = true;
    const tick = async () => {
      try {
        const run = await api.getDshRun(agentRunId);
        if (!alive) return;
        const settled = isRunSettled(run);
        const text = runText(run);
        setAgentTurns((prev) => prev.map((turn) => (turn.runId === run.run_id
          ? {
            ...turn,
            text: text || turn.text,
            status: settled ? (isRunOk(run) ? "done" : "failed") : "running",
            durationMs: run.duration_seconds,
          }
          : turn)));
        if (settled) {
          setAgentRunId(null);
          setAgentBusy(false);
          void loadChanges();
          void loadTask(projectId);
        }
      } catch (error) {
        if (!alive) return;
        setAgentRunId(null);
        setAgentBusy(false);
        setAgentError(error instanceof ApiError ? error.message : "无法获取 Run 状态");
      }
    };
    void tick();
    const timer = window.setInterval(() => { void tick(); }, 1000);
    return () => { alive = false; window.clearInterval(timer); };
  }, [agentRunId, loadChanges, loadTask, projectId]);

  /* ---------- 派生展示数据 ---------- */

  const tree = useMemo(() => buildTree(entries), [entries]);
  const rootName = treeRoot ? (treeRoot.split("/").filter(Boolean).pop() ?? treeRoot) : "工作区";
  const activeProjectName = projects.find((project) => project.id === projectId)?.name ?? "未登记项目";
  const activeProjectFolders = projectFolders[projectId ?? ""] ?? [];
  const visibleProjectFolders = activeProjectFolders.length > 0
    ? activeProjectFolders
    : treeRoot ? [treeRoot] : [];
  useEffect(() => {
    const refresh = () => {
      try { setProjectFolders(JSON.parse(window.localStorage.getItem("flux.workspace.project-folders") ?? "{}") as Record<string, string[]>); }
      catch { setProjectFolders({}); }
    };
    window.addEventListener("flux:workspace-folders-changed", refresh);
    return () => window.removeEventListener("flux:workspace-folders-changed", refresh);
  }, []);

  useEffect(() => {
    const keyword = search.trim();
    if (railPanel !== "search" || !projectId || !keyword) {
      setSearchHits([]);
      setSearchLoading(false);
      setSearchError(null);
      return;
    }
    let alive = true;
    setSearchLoading(true);
    setSearchError(null);
    const timer = window.setTimeout(() => {
      api.searchWorkspace(projectId, keyword, { maxResults: 200, caseSensitive: searchCaseSensitive, regex: searchRegex })
        .then((hits) => {
          if (alive) setSearchHits(hits);
        })
        .catch((error) => {
          if (!alive) return;
          setSearchHits([]);
          setSearchError(errorMessage(error));
        })
        .finally(() => {
          if (alive) setSearchLoading(false);
        });
    }, 180);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [projectId, railPanel, search, searchCaseSensitive, searchRegex]);
  const assistantTurns = useMemo(
    () => taskMessages.filter((message) => message.role === "assistant"),
    [taskMessages],
  );
  const planSteps = useMemo(
    () => assistantTurns.flatMap((message) => message.payload?.steps ?? []),
    [assistantTurns],
  );
  const lastModel = useMemo(() => {
    for (let i = assistantTurns.length - 1; i >= 0; i -= 1) {
      const model = assistantTurns[i]?.payload?.model;
      if (model) return model;
    }
    return null;
  }, [assistantTurns]);

  const taskChanges = useMemo(
    () => (task ? changes.filter((change) => change.task_id === task.id) : []),
    [changes, task],
  );

  const activeFile = activeTab && activeTab !== CHANGES_TAB ? files[activeTab] : undefined;

  /* 跳转行只需消费一次：留给 Monaco 一帧时间滚动，之后清掉，避免切回来又跳一次 */
  useEffect(() => {
    if (!revealLine) return;
    const timer = window.setTimeout(() => setRevealLine(null), 1200);
    return () => window.clearTimeout(timer);
  }, [revealLine]);

  /** 未保存改动优先于后端内容；没有改动时用读到的原文 */
  const activeDraft = activeTab && activeTab !== CHANGES_TAB ? edits[activeTab] : undefined;
  const activeText = activeDraft ?? activeFile?.content ?? "";
  const hasDraft = activeDraft !== undefined && activeDraft !== activeFile?.content;

  const changedLines = useMemo(() => {
    if (!activeTab || activeTab === CHANGES_TAB) return new Set<number>();
    const numbers = new Set<number>();
    for (const change of changes) {
      if (change.file_path !== activeTab) continue;
      for (const row of parseUnifiedDiff(change.diff)) {
        if (row.kind === "add" && row.newNo) numbers.add(Number(row.newNo));
      }
    }
    return numbers;
  }, [changes, activeTab]);

  /** 当前打开文件对应的变更（同一文件多条时 pending 优先，与 changeByPath 同口径） */
  const activeChange = activeTab && activeTab !== CHANGES_TAB ? changeByPath.get(activeTab) : undefined;
  /** 统一视图：只渲染 diff 片段（旧新对比，不铺整文件） */
  const changeRows = useMemo(() => (activeChange ? parseUnifiedDiff(activeChange.diff) : []), [activeChange]);

  /** AI 补全：走统一 LLM 接口；没有配置供应商时静默降级（返回 null → 不显示 ghost） */
  const aiComplete = useCallback(
    (input: AiCompletionInput) =>
      api
        .chat({ messages: buildCompletionMessages(input), project_id: projectId ?? undefined })
        .then((result) => result.content)
        .catch(() => null),
    [projectId],
  );

  /** 保存当前文件：写回工作区后把后端返回的内容作为新基线，改动随之清空 */
  const [saveBusy, setSaveBusy] = useState(false);
  const saveActiveFile = useCallback(async () => {
    if (!projectId || !activeTab || activeTab === CHANGES_TAB) return;
    const draft = edits[activeTab];
    if (draft === undefined || draft === files[activeTab]?.content) return;
    if (!desktop?.isDesktop) {
      toast("保存到磁盘需要使用 Flux 桌面版；Web 端改动只留在当前会话", "error");
      return;
    }
    setSaveBusy(true);
    try {
      const saved = await api.saveFile(projectId, activeTab, draft);
      setFiles((prev) => ({ ...prev, [activeTab]: saved }));
      setEdits((prev) => {
        const next = { ...prev };
        delete next[activeTab];
        return next;
      });
      toast(`已保存 ${activeTab.split("/").pop() ?? activeTab}`);
    } catch (error) {
      toast(errorMessage(error), "error");
    } finally {
      setSaveBusy(false);
    }
  }, [activeTab, desktop?.isDesktop, edits, files, projectId]);

  const runningTask = task?.status === "running";
  const branch = gitStatus?.branch ?? null;

  /* ---------- 渲染：文件树 ---------- */

  const renderNodes = (nodes: TreeNode[]): ReactNode =>
    nodes.map((node) => {
      if (node.kind === "dir") {
        const isOpen = expanded.has(node.path);
        return (
          <li key={node.path} className={isOpen ? "open" : undefined}>
            <div className="t-row" role="button" tabIndex={0} aria-expanded={isOpen} onClick={() => void toggleDir(node.path)} onKeyDown={event => { if (["Enter", " "].includes(event.key)) { event.preventDefault(); void toggleDir(node.path); } }}>
              <span className="t-chev">{isOpen ? "▾" : "▸"}</span>
              <FileIcon kind={isOpen ? "folder-open" : "folder"} />
              <span className="t-name">{node.name}</span>
            </div>
            <ul>{isOpen ? renderNodes(node.children) : null}</ul>
          </li>
        );
      }
      const change = changeByPath.get(node.path);
      const isCurrent = activeTab === node.path;
      return (
        <li key={node.path}>
          <div
            className={`t-row is-file${isCurrent ? " is-current" : ""}`}
            role="button"
            tabIndex={0}
            aria-current={isCurrent ? "true" : undefined}
            onKeyDown={event => { if (["Enter", " "].includes(event.key)) { event.preventDefault(); openFile(node.path); } }}
            onClick={() => openFile(node.path)}
          >
            <FileIcon kind={fileKind(node.path)} />
            <span className="t-name">{node.name}</span>
            {change ? (
              <span className="t-badge">
                {change.status === "pending" ? "M" : change.status === "applied" ? "✓" : "!"}
              </span>
            ) : null}
          </div>
        </li>
      );
    });

  /* ---------- 渲染：编辑器主体 ---------- */

  const renderEditor = () => {
    if (activeTab === CHANGES_TAB) {
      return (
        <>
          <div className="ed-crumbs">
            <span>{rootName}</span>
            <i>›</i>
            <b>{exactChange?.file_path ?? "变更审核"}</b>
            {focusedChangeId ? <button type="button" className="link" onClick={() => setFocusedChangeId(null)}>全部变更</button> : null}
            {exactChange ? <NativeIdeButton changeId={exactChange.id} /> : null}
          </div>
          <div className="ed-body">
            {focusedChangeId && !exactChange ? (
              <div className="ed-empty" role={changeError ? "alert" : "status"}>
                {changeError ?? (changeLoading ? "正在读取变更…" : "正在打开变更…")}
              </div>
            ) : editorChanges.length === 0 ? (
              <div className="ed-empty">
                <div>还没有变更提案。</div>
                <div>在 Solo 里描述需求，或让 Agent 产出改动后，待审 Diff 会出现在这里。</div>
              </div>
            ) : (
              <div>
                {editorChanges.map((change) => {
                  const badge = changeBadge(change);
                  return (
                    <div key={change.id}>
                      <div className="diff-banner">
                        <b>{change.file_path}</b>
                        <span>
                          {kindLetter(change.kind)} · {kindLabel(change.kind)} · +{change.added_lines} −
                          {change.removed_lines}
                        </span>
                        <span className={`tl-badge ${badge.cls}`}>{badge.label}</span>
                        <div className="diff-actions">
                          <button
                            type="button"
                            className="btn btn-ghost btn-xs"
                            onClick={() => openFile(change.file_path)}
                          >
                            打开文件
                          </button>
                          {isReviewableChange(change) ? (
                            <>
                              <button
                                type="button"
                                className="btn btn-ghost btn-xs"
                                disabled={actionBusyId === change.id}
                                onClick={() => openReview(change)}
                              >
                                退回…
                              </button>
                              <button
                                type="button"
                                className="btn btn-primary btn-xs"
                                disabled={actionBusyId === change.id}
                                onClick={() => void runChangeAction(change, "apply")}
                              >
                                {actionBusyId === change.id ? "落盘中…" : "批准并落盘"}
                              </button>
                            </>
                          ) : change.status === "applied" ? (
                            <button
                              type="button"
                              className="btn btn-ghost btn-xs"
                              disabled={actionBusyId === change.id}
                              onClick={() => void runRollback(change)}
                            >
                              回滚
                            </button>
                          ) : null}
                        </div>
                      </div>
                      {change.reason || change.summary ? <p className="proposal-rationale">{change.reason ?? change.summary}</p> : null}
                      {reviewError?.id === change.id && change.status !== "failed" ? <p className="proposal-rationale t-err" role="alert">{reviewError.message}</p> : null}
                      <ProposalVerification change={change} />
                      <div className="diff-view">
                        {parseUnifiedDiff(change.diff).map((row, index) => (
                          <div className={`dl ${row.kind}`} key={`${change.id}-${index}`}>
                            <span className="lno old">{row.oldNo}</span>
                            <span className="lno new">{row.newNo}</span>
                            <span className="dc">{row.text}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      );
    }

    if (!activeTab) {
      return (
        <>
          <div className="ed-crumbs">
            <span>{rootName}</span>
          </div>
          <div className="ed-body">
            <div className="ed-empty">
              <div>没有打开的文件。</div>
              <div>从左侧文件树点一个文件，或在命令面板（⌘K）里切换视图与面板。</div>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={() => {
                  setChangesTabOpen(true);
                  setActiveTab(CHANGES_TAB);
                }}
              >
                查看变更提案 Diff
              </button>
            </div>
          </div>
        </>
      );
    }

    const parts = activeTab.split("/");
    return (
      <>
        <div className="ed-crumbs">
          {parts.map((part, index) => (
            <span key={`${part}-${index}`}>
              {index === parts.length - 1 ? <b>{part}</b> : <span>{part}</span>}
              {index === parts.length - 1 ? null : <i>›</i>}
            </span>
          ))}
        </div>
        <div className="ed-body">
          {fileError ? (
            <div className="ed-empty">
              <div>无法读取该文件：{fileError}</div>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => void loadTree(projectId)}>
                刷新文件树
              </button>
            </div>
          ) : fileBusy && !activeFile ? (
            <div className="ed-empty">正在读取 {activeTab} …</div>
          ) : activeFile ? (
            <>
              {activeFile.truncated ? (
                <div className="diff-banner">
                  <b>文件较大</b>
                  <span>
                    只显示前 256 KiB（文件真实大小 {activeFile.size} 字节）——内容被截断，编辑器只读
                  </span>
                </div>
              ) : hasDraft ? (
                <div className="diff-banner">
                  <b>未保存改动</b>
                  <span>{desktop?.isDesktop ? "⌘S 或点右侧按钮写回磁盘" : "Web 端改动只留在当前会话"}</span>
                  <div className="diff-actions">
                    <button
                      type="button"
                      className="btn btn-ghost btn-xs"
                      onClick={() => {
                        setEdits((prev) => {
                          const next = { ...prev };
                          delete next[activeTab];
                          return next;
                        });
                        toast("已还原为该文件已保存的内容");
                      }}
                    >
                      还原
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-xs"
                      disabled={saveBusy || !desktop?.isDesktop}
                      onClick={() => void saveActiveFile()}
                    >
                      {saveBusy ? "保存中…" : "保存"}
                    </button>
                  </div>
                </div>
              ) : null}
              {activeChange && codeView === "unified" ? (
                /* 统一视图：只给 AI 改动的片段，看旧新对比 */
                <div className="diff-view">
                  {changeRows.map((row, index) => (
                    <div className={`dl ${row.kind}`} key={index}>
                      <span className="lno old">{row.oldNo}</span>
                      <span className="lno new">{row.newNo}</span>
                      <span className="dc">{row.text}</span>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="ed-file">
                  <MonacoCodeArea
                    projectId={projectId}
                    workspaceRoot={treeRoot}
                    path={activeTab}
                    value={activeText}
                    readOnly={activeFile.truncated}
                    changedLines={changedLines}
                    revealLine={revealLine && revealLine.path === activeTab ? revealLine.line : null}
                    catalog={catalog}
                    onChange={(next) => setEdits((prev) => ({ ...prev, [activeTab]: next }))}
                    onSave={() => void saveActiveFile()}
                    onOpenFile={(path, line) => openFileAtLine(path, line ?? 1)}
                    onLspStatus={(status, message) => setLspState({ status, message })}
                    aiComplete={aiComplete}
                  />
                </div>
              )}
            </>
          ) : (
            <div className="ed-empty">正在准备编辑器…</div>
          )}
        </div>
      </>
    );
  };

  /* ---------- 渲染：底部面板 ---------- */

  const renderBottom = () => {
    if (bottomTab === "problems") {
      return (
        <div className="bp-rows">
          {terminalProblemsLoading ? (
            <span className="bp-empty">正在读取最近 Agent Terminal 的诊断输出…</span>
          ) : terminalProblemsError && terminalProblems.length === 0 ? (
            <span className="bp-empty">Agent Terminal 诊断读取失败：{terminalProblemsError}</span>
          ) : problems.length === 0 ? (
            <span className="bp-empty">当前没有已捕获的问题。Agent、测试、构建、落盘失败与崩溃恢复问题会自动出现在这里。</span>
          ) : (
            problems.map((problem) => (
              <button
                type="button"
                className="bp-row bp-problem"
                key={problem.id}
                onClick={() => {
                  if (problem.changeId) {
                    openChange(problem.changeId);
                  } else if (problem.path) {
                    void openFileAtLine(problem.path, problem.line ?? 1);
                  }
                }}
              >
                <span className={`bp-who ${problem.severity === "error" ? "t-err" : "t-warn"}`}>
                  {problem.severity === "error" ? "错误" : "警告"}
                </span>
                <span className="bp-who t-dim">{problem.source}</span>
                <span className="bp-tx">{problem.path ?? "工作区"}</span>
                {problem.line ? <span className="bp-line">:{problem.line}</span> : null}
                <span className="bp-problem-message">{problem.message}</span>
              </button>
            ))
          )}
        </div>
      );
    }

    if (bottomTab === "flow") {
      return (
        <div className="bp-rows">
          {taskMessages.length === 0 ? (
            <span className="bp-empty">
              暂无任务流：在 Solo 提交需求后，你与平台助手的每条消息都会落库并显示在这里。
            </span>
          ) : (
            taskMessages.map((message) => (
              <div className="bp-row" key={message.id}>
                <span className="bp-time">{clockOf(message.created_at)}</span>
                <span className={message.role === "assistant" ? "bp-who t-ok" : "bp-who t-blue"}>
                  {message.role === "assistant" ? "Flux" : "你"}
                </span>
                <span className="bp-tx t-cmd">{message.content}</span>
              </div>
            ))
          )}
        </div>
      );
    }
    return (
      <div className="bp-rows">
        {recoveryItems.length > 0 ? (
          <div className="bp-row rec-banner">
            <span className="bp-who t-err">需确认</span>
            <span className="bp-tx">
              有 {recoveryItems.length} 项改动在崩溃恢复时发现被外部修改过，Flux 没有覆盖，等你决定
            </span>
            <button
              type="button"
              className="btn btn-ghost btn-xs"
              onClick={() => setRecoveryOpenId(recoveryItems[0]?.change_id ?? null)}
            >
              查看详情
            </button>
          </div>
        ) : null}
        {openChanges.length === 0 ? (
          <span className="bp-empty">暂无变更提案：Agent 产出改动后会出现在这里，需人工批准才落盘。</span>
        ) : (
          openChanges.map((change) => {
            const badge = changeBadge(change);
            return (
              <div className="bp-row" key={change.id}>
                <span className="bp-who t-dim">
                  {kindLetter(change.kind)} · {badge.label}
                </span>
                <span className="bp-tx">{change.file_path}</span>
                <span className="t-ok">
                  +{change.added_lines} −{change.removed_lines}
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-xs"
                  onClick={() => {
                    if (isReviewableChange(change)) openReview(change);
                    else openChange(change.id);
                  }}
                >
                  {isReviewableChange(change) ? "审核" : "查看 Diff"}
                </button>
                {change.status === "applied" ? (
                  <button
                    type="button"
                    className="btn btn-ghost btn-xs"
                    disabled={actionBusyId === change.id}
                    onClick={() => void runRollback(change)}
                  >
                    回滚
                  </button>
                ) : null}
              </div>
            );
          })
        )}
      </div>
    );
  };

  /* ---------- 渲染：页面 ---------- */

  return (
    <div className={`view view-ide${desktopMode ? " is-desktop-workspace" : ""}${isMobile ? " is-narrow-workspace" : ""}`} data-project-id={projectId ?? ""} data-workspace-root={treeRoot}>
      {!desktopMode ? <header className="ide-top">
        <div className="it-left">
          <button type="button" className="icon-btn" title="返回 Solo" onClick={onBackToSolo}>
            <svg viewBox="0 0 24 24" className="logo-mark">
              <path d="M12 2 22 12 12 22 2 12Z" fill="currentColor" />
            </svg>
          </button>
        </div>
        <button type="button" className="it-search" onClick={openCommandPalette}>
          <span className="k">⌘K</span>
          <span>打开命令面板…</span>
        </button>
        <div className="it-right">
          <button
            type="button"
            className={`icon-btn m-hide${focusMode ? " is-on" : ""}`}
            title="专注模式：隐藏所有面板，只保留编辑器（⌘\）"
            onClick={toggleFocus}
          >
            <svg viewBox="0 0 20 20" className="ic">
              <path d="M4 8V4h4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M16 8V4h-4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M4 12v4h4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M16 12v4h-4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
          <button
            type="button"
            className="icon-btn m-only"
            title="文件资源管理器"
            onClick={() => {
              setFilesCollapsed(false);
              setMPanel((prev) => (prev === "files" ? "none" : "files"));
            }}
          >
            <svg viewBox="0 0 20 20" className="ic">
              <path
                d="M3 5.5A1.5 1.5 0 0 1 4.5 4h3l1.6 2H16a1.5 1.5 0 0 1 1.5 1.5v7A1.5 1.5 0 0 1 16 16H4.5A1.5 1.5 0 0 1 3 14.5Z"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinejoin="round"
              />
            </svg>
          </button>
          <button
            type="button"
            className="icon-btn m-only"
            title="Agent 面板"
            onClick={() => {
              setAgentClosed(false);
              setMPanel((prev) => (prev === "agent" ? "none" : "agent"));
            }}
          >
            <span className="ic-tx">AI</span>
          </button>
          <button
            type="button"
            className="icon-btn"
            title="底部面板 (⌘J)"
            onClick={toggleBottom}
          >
            <span className="ic-tx">&gt;_</span>
          </button>
          {runningTask ? (
            <span className="pill pill-run m-hide">
              <i className="dot" />
              Agent 运行中
            </span>
          ) : (
            <span className="pill m-hide">{task ? "Agent 待命" : "暂无任务"}</span>
          )}
          <button
            type="button"
            className="icon-btn m-hide"
            title="设置"
            onClick={onOpenSettings}
          >
            <svg viewBox="0 0 20 20" className="ic">
              <circle cx="10" cy="10" r="2.6" fill="none" stroke="currentColor" strokeWidth="1.4" />
              <path
                d="M10 2.8v2M10 15.2v2M2.8 10h2M15.2 10h2M4.9 4.9l1.4 1.4M13.7 13.7l1.4 1.4M15.1 4.9l-1.4 1.4M6.3 13.7l-1.4 1.4"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
              />
            </svg>
          </button>
          <span className="avatar m-hide" aria-label="本地实例">F</span>
        </div>
      </header> : null}

      <div className="ide-body">
        {active && desktopWorkspace?.embeddedEnabled && !filesCollapsed ? (
          <EmbeddedIdeSurface projectId={projectId} taskId={sharedTaskId ?? null} changeId={activeTab === CHANGES_TAB ? focusedChangeId : null} />
        ) : null}
        {desktopMode ? (
          <nav className="ide-activity" aria-label="IDE 工具">
            {IDE_TOOLS.map(({ panel, icon, label }) => {
              const badgeCount =
                panel === "git"
                  ? (gitStatus?.files.length ?? 0)
                  : panel === "changes"
                    ? pendingChanges.length
                    : 0;
              return (
                <button
                  key={panel}
                  type="button"
                  aria-label={label}
                  aria-pressed={railPanel === panel && (isMobile ? mPanel === "files" : !filesCollapsed)}
                  onClick={() => openRail(panel)}
                >
                  <Icon name={icon} />
                  {badgeCount > 0 ? <em className="ide-activity-badge">{badgeCount > 99 ? "99+" : badgeCount}</em> : null}
                  <span aria-hidden="true">{label}</span>
                </button>
              );
            })}
          </nav>
        ) : null}
        {/* 移动端抽屉遮罩：点空白处收起文件/Agent 抽屉 */}
        <div
          className={`m-scrim${isMobile && mPanel !== "none" ? " is-open" : ""}`}
          aria-hidden="true"
          onClick={() => setMPanel("none")}
        />
        <aside className="ide-files">
          <div className="fl-head">
            <b>{IDE_TOOLS.find((tool) => tool.panel === railPanel)?.label ?? "资源管理器"}</b>
            <div className="fl-head-actions">
              {railPanel === "files" ? (
                <>
                  {desktop?.isDesktop ? (
                    <>
                      <button
                        type="button"
                        className="icon-btn sm"
                        title="新建文件"
                        aria-label="新建文件"
                        onClick={() => window.dispatchEvent(new CustomEvent("flux:explorer-create", { detail: "file" }))}
                      >
                        <Icon name="fileplus" />
                      </button>
                      <button
                        type="button"
                        className="icon-btn sm"
                        title="新建文件夹"
                        aria-label="新建文件夹"
                        onClick={() => window.dispatchEvent(new CustomEvent("flux:explorer-create", { detail: "directory" }))}
                      >
                        <Icon name="folderplus" />
                      </button>
                    </>
                  ) : null}
                  {expanded.size > 0 ? (
                    <button
                      type="button"
                      className="icon-btn sm"
                      title="全部折叠"
                      aria-label="全部折叠"
                      onClick={() => setExpanded(new Set())}
                    >
                      <Icon name="collapse" />
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="icon-btn sm"
                    title="刷新文件树"
                    aria-label="刷新文件树"
                    onClick={() => void loadTree(projectId)}
                  >
                    <Icon name="refresh" />
                  </button>
                </>
              ) : null}
              {railPanel === "git" ? (
                <button
                  type="button"
                  className="icon-btn sm"
                  title="刷新 Git 状态"
                  aria-label="刷新 Git 状态"
                  onClick={() => void loadGit()}
                >
                  <Icon name="refresh" />
                </button>
              ) : null}
              {railPanel === "changes" ? (
                <button
                  type="button"
                  className="icon-btn sm"
                  title="刷新变更提案"
                  aria-label="刷新变更提案"
                  onClick={() => void loadChanges()}
                >
                  <Icon name="refresh" />
                </button>
              ) : null}
              <button
                type="button"
                className="icon-btn sm m-only"
                title="关闭抽屉"
                onClick={() => setMPanel("none")}
              >
                ×
              </button>
            </div>
          </div>

          {railPanel === "files" ? (
            <div className="fl-panel">
              {treeLoading && entries.length === 0 ? (
                <div className="fl-empty">正在读取工作区文件树…</div>
              ) : treeError ? (
                <div className="fl-empty">{treeError}</div>
              ) : tree.length === 0 ? (
                <div className="fl-empty">工作区里没有可展示的文件。</div>
              ) : (
                <ul className="tree">
                  <li className="t-root open">
                    <div className="t-row" tabIndex={0} aria-label="工作区根目录">
                      <span className="t-chev">▾</span>
                      <FileIcon kind="folder-open" />
                      <span className="t-name">{activeProjectName}</span>
                    </div>
                    <ul>
                      {visibleProjectFolders.map((folder) => <li key={folder} className="open">
                        <div className="t-row" title={folder}><span className="t-chev">▾</span><FileIcon kind="folder-open" /><span className="t-name">{folder.split(/[\\/]/).filter(Boolean).at(-1) ?? folder}</span></div>
                        {folder.replace(/[\\/]+$/, "") === treeRoot.replace(/[\\/]+$/, "") ? <ul>{renderNodes(tree)}</ul> : null}
                      </li>)}
                    </ul>
                  </li>
                </ul>
              )}
              {treeTruncated ? (
                <div className="fl-empty">条目过多，只展示前 2000 项（后端截断标记 truncated=true）。</div>
              ) : null}
            </div>
          ) : null}

          {railPanel === "search" ? (
            <div className="fl-panel">
              <div className="fl-search-stack">
                <div className="fl-search">
                  <input
                    value={search}
                    placeholder="搜索工作区代码…"
                    onChange={(event) => setSearch(event.target.value)}
                  />
                  <button type="button" className={searchCaseSensitive ? "is-active" : ""} onClick={() => setSearchCaseSensitive((value) => !value)} title="区分大小写">Aa</button>
                  <button type="button" className={searchRegex ? "is-active" : ""} onClick={() => setSearchRegex((value) => !value)} title="正则表达式">.*</button>
                </div>
                <div className="fl-replace">
                  <input
                    value={replaceText}
                    placeholder="替换为…"
                    onChange={(event) => setReplaceText(event.target.value)}
                  />
                  <button
                    type="button"
                    className="btn btn-ghost btn-xs"
                    disabled={!search.trim() || replaceBusy || !desktop?.isDesktop}
                    onClick={() => void replaceAllSearch()}
                    title={desktop?.isDesktop ? "替换 Workspace 中所有匹配项" : "全部替换需要桌面版"}
                  >
                    {replaceBusy ? "替换中…" : "全部替换"}
                  </button>
                </div>
              </div>
              {search.trim() === "" ? (
                <div className="fl-empty">搜索工作区内的代码内容，点击结果可直接打开文件并定位到对应行。</div>
              ) : searchLoading ? (
                <div className="fl-empty">正在搜索「{search.trim()}」…</div>
              ) : searchError ? (
                <div className="fl-empty">{searchError}</div>
              ) : searchHits.length === 0 ? (
                <div className="fl-empty">没有匹配「{search.trim()}」。</div>
              ) : (
                <ul className="search-list">
                  {searchHits.map((entry, index) => (
                    <li
                      key={`${entry.path}:${entry.line}:${entry.column}:${index}`}
                      className="search-item"
                      onClick={() => openFileAtLine(entry.path, entry.line)}
                      title={`${entry.path}:${entry.line}:${entry.column}`}
                    >
                      <FileIcon kind={fileKind(entry.path)} />
                      <span className="search-hit-main">
                        <span className="search-path">{entry.path}</span>
                        <span className="search-hit-line">{entry.line}:{entry.column}</span>
                        <span className="search-hit-preview">{entry.text}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : null}
          {railPanel === "git" ? (
            <div className="fl-panel fl-git-panel">
              <div className="fl-git-branch">
                <Icon name="branch" />
                <b>{branch ?? "未关联 Git 仓库"}</b>
                {gitStatus ? (
                  <span className="fl-git-pill">
                    {gitStatus.detached ? "分离 HEAD" : gitStatus.clean ? "干净" : `${gitStatus.files.length} 改动`}
                  </span>
                ) : null}
              </div>

              {gitError ? (
                <div className="fl-empty">{gitError}</div>
              ) : gitStatus ? (
                <>
                  <div className="fl-git-commit">
                    <textarea
                      rows={2}
                      value={commitMessage}
                      placeholder={
                        committablePaths.length > 0
                          ? "输入提交说明（默认基于最新落盘变更生成）…"
                          : stagedFiles.length > 0
                            ? "输入提交说明…"
                            : "暂存文件或落盘提案后可提交"
                      }
                      disabled={committablePaths.length === 0 && stagedFiles.length === 0}
                      onChange={(event) => {
                        setCommitMessage(event.target.value);
                        setCommitTouched(true);
                        window.localStorage.setItem(LS_COMMIT_TOUCHED, "1");
                      }}
                      onKeyDown={(event) => {
                        if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
                          event.preventDefault();
                          if (stagedFiles.length > 0) void handleCommitStaged();
                          else if (committablePaths.length > 0) void handleCommit();
                        }
                      }}
                    />
                    <div className="fl-git-commit-actions">
                      {stagedFiles.length > 0 ? (
                        <button
                          type="button"
                          className="btn btn-primary btn-xs"
                          disabled={commitBusy || !commitMessage.trim()}
                          onClick={() => void handleCommitStaged()}
                        >
                          {commitBusy ? "提交中…" : `提交暂存区 (${stagedFiles.length})`}
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="btn btn-primary btn-xs"
                          disabled={commitBusy || committablePaths.length === 0 || !commitMessage.trim()}
                          onClick={() => void handleCommit()}
                        >
                          {commitBusy
                            ? "提交中…"
                            : committablePaths.length > 0
                              ? `提交已落盘 (${committablePaths.length})`
                              : "提交"}
                        </button>
                      )}
                    </div>
                    {lastCommit ? (
                      <div className="fl-git-last">
                        已提交 <code>{lastCommit.short_sha}</code> · {lastCommit.files.length} 个文件
                      </div>
                    ) : null}
                  </div>

                  {stagedFiles.length > 0 ? (
                    <div className="fl-git-section">
                      <div className="fl-git-sec-head">
                        <span>暂存的更改 ({stagedFiles.length})</span>
                        <button
                          type="button"
                          className="link"
                          onClick={() => void stageGitPaths(stagedFiles.map((file) => file.path), false)}
                        >
                          全部取消
                        </button>
                      </div>
                      <ul className="git-changes">
                        {stagedFiles.map((file) => (
                          <li key={`staged-${file.path}`} className="gc">
                            <button
                              type="button"
                              className="gc-open"
                              onClick={() => {
                                const change = changeByPath.get(file.path);
                                if (change) openChange(change.id);
                                else openFile(file.path);
                              }}
                              title={file.path}
                            >
                              <FileIcon kind={fileKind(file.path)} />
                              <span className="gc-name">{file.path}</span>
                            </button>
                            <button
                              type="button"
                              className="gc-act"
                              title="取消暂存"
                              aria-label={`取消暂存 ${file.path}`}
                              onClick={() => void stageGitPaths([file.path], false)}
                            >
                              −
                            </button>
                            <span className="gc-badge is-staged">{file.index_status.trim() || "M"}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  <div className="fl-git-section">
                    <div className="fl-git-sec-head">
                      <span>更改 ({unstagedFiles.length})</span>
                      {unstagedFiles.length > 0 ? (
                        <button
                          type="button"
                          className="link"
                          onClick={() => void stageGitPaths(unstagedFiles.map((file) => file.path), true)}
                        >
                          全部暂存
                        </button>
                      ) : null}
                    </div>
                    {unstagedFiles.length > 0 ? (
                      <ul className="git-changes">
                        {unstagedFiles.map((file) => (
                          <li key={`unstaged-${file.path}`} className="gc">
                            <button
                              type="button"
                              className="gc-open"
                              onClick={() => {
                                const change = changeByPath.get(file.path);
                                if (change) openChange(change.id);
                                else openFile(file.path);
                              }}
                              title={file.path}
                            >
                              <FileIcon kind={fileKind(file.path)} />
                              <span className="gc-name">{file.path}</span>
                            </button>
                            <button
                              type="button"
                              className="gc-act"
                              title="暂存此文件"
                              aria-label={`暂存 ${file.path}`}
                              onClick={() => void stageGitPaths([file.path], true)}
                            >
                              +
                            </button>
                            <span className="gc-badge">{gitLetter(file)}</span>
                          </li>
                        ))}
                      </ul>
                    ) : stagedFiles.length === 0 ? (
                      <div className="fl-empty">工作区干净：没有未提交的改动。</div>
                    ) : null}
                  </div>
                </>
              ) : (
                <div className="fl-empty">正在读取 Git 状态…</div>
              )}
            </div>
          ) : null}

          {railPanel === "debug" ? (
            <div className="fl-panel">
              <div className="fl-empty">
                本版本不含调试器接入。要验证代码改动，用底部面板的「变更提案」批准落盘 —— 落盘时会自动运行项目测试命令。
              </div>
            </div>
          ) : null}

          {railPanel === "changes" ? (
            <div className="fl-panel ide-review-list">
              {openChanges.length === 0 ? <div className="fl-empty">还没有变更提案。</div> : openChanges.map((change) => (
                <button
                  key={change.id}
                  type="button"
                  aria-current={focusedChangeId === change.id ? "true" : undefined}
                  onClick={() => openChange(change.id)}
                >
                  <Icon name="diff" />
                  <span title={change.file_path}>{change.file_path}</span>
                  <small>{changeBadge(change).label}</small>
                </button>
              ))}
            </div>
          ) : null}
          {railPanel === "ext" ? (
            <div className="fl-panel">
              <div className="fl-empty">
                扩展市场尚未接入。当前工作区由 Flux 只读打开，写盘统一走人工审核（ApplyEngine）。
              </div>
            </div>
          ) : null}
        </aside>

        <main className="ide-center">
          <div className="ed-tabs">
            <div className="ed-tabs-strip">
              {openTabs.map((path) => (
                <button
                  type="button"
                  key={path}
                  className={`ed-tab${activeTab === path ? " is-active" : ""}`}
                  onClick={() => setActiveTab(path)}
                >
                  <FileIcon kind={fileKind(path)} />
                  {path.split("/").pop() ?? path}
                  <span
                    className="tab-x"
                    onClick={(event) => {
                      event.stopPropagation();
                      closeTab(path);
                    }}
                  >
                    ×
                  </span>
                </button>
              ))}
              {changesTabOpen ? (
                <button
                  type="button"
                  className={`ed-tab${activeTab === CHANGES_TAB ? " is-active" : ""}`}
                  onClick={() => setActiveTab(CHANGES_TAB)}
                >
                  <FileIcon kind="diff" />
                  变更审核
                  <span className="tab-count">{openChanges.length}</span>
                  <span
                    className="tab-x"
                    onClick={(event) => {
                      event.stopPropagation();
                      closeTab(CHANGES_TAB);
                    }}
                  >
                    ×
                  </span>
                </button>
              ) : null}
            </div>
            {activeChange ? (
              <div className="ed-viewseg">
                <button
                  type="button"
                  className={`ed-viewseg-b${codeView === "split" ? " is-active" : ""}`}
                  onClick={() => setCodeView("split")}
                  title="编辑器视图：正常编辑当前文件，AI 新增行在行号槽标绿"
                >
                  编辑
                </button>
                <button
                  type="button"
                  className={`ed-viewseg-b${codeView === "unified" ? " is-active" : ""}`}
                  onClick={() => setCodeView("unified")}
                  title="只看 AI 改动的片段，与原文对比，不展示整文件"
                >
                  Diff
                </button>
              </div>
            ) : null}
            <div className="flx-pop-anchor">
              <button
                type="button"
                className="icon-btn sm"
                title="标签页操作"
                aria-label="标签页操作"
                aria-expanded={tabMenuOpen}
                onClick={() => setTabMenuOpen((prev) => !prev)}
              >
                …
              </button>
              {tabMenuOpen ? (
                <>
                  <button
                    type="button"
                    className="flx-pop-backdrop"
                    aria-label="关闭标签菜单"
                    onClick={() => setTabMenuOpen(false)}
                  />
                  <div className="flx-pop-menu ed-tab-menu" role="menu">
                    {!changesTabOpen ? (
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => {
                          setTabMenuOpen(false);
                          setChangesTabOpen(true);
                          setActiveTab(CHANGES_TAB);
                        }}
                      >
                        打开变更审核标签
                      </button>
                    ) : null}
                    <button
                      type="button"
                      role="menuitem"
                      disabled={openTabs.length === 0}
                      onClick={() => {
                        setTabMenuOpen(false);
                        const keep = activeTab && activeTab !== CHANGES_TAB ? [activeTab] : [];
                        setOpenTabs(keep);
                      }}
                    >
                      关闭其他文件标签
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      disabled={openTabs.length === 0 && !changesTabOpen}
                      onClick={() => {
                        setTabMenuOpen(false);
                        setOpenTabs([]);
                        setChangesTabOpen(false);
                        setActiveTab(null);
                      }}
                    >
                      关闭全部标签
                    </button>
                  </div>
                </>
              ) : null}
            </div>
          </div>
          {renderEditor()}
          <div className={`ide-bottom${bottomTab === "terminal" ? " has-human-terminal" : ""}`} style={{ height: bottomHeight }}>
            <div className="bp-resizer" title="拖动调整高度" onMouseDown={onResizerDown} />
            <div className="bp-head">
              <button type="button" className={`bp-tab human-terminal-trigger${bottomOpen && bottomTab === "terminal" ? " is-active" : ""}`}
                aria-pressed={bottomOpen && bottomTab === "terminal"} onClick={() => showBottom("terminal")}>
                终端
              </button>
              <button
                type="button"
                className={`bp-tab${bottomTab === "problems" ? " is-active" : ""}`}
                onClick={() => showBottom("problems")}
              >
                问题<em>{problems.length}</em>
              </button>
              <button
                type="button"
                className={`bp-tab${bottomTab === "flow" ? " is-active" : ""}`}
                onClick={() => showBottom("flow")}
              >
                {desktopMode ? "输出" : "AI 任务流"}<em>{taskMessages.length}</em>
              </button>
              <button
                type="button"
                className={`bp-tab${bottomTab === "changes" ? " is-active" : ""}`}
                onClick={() => showBottom("changes")}
              >
                变更提案<em>{openChanges.length}</em>
              </button>
              <span className="bp-gap" />
              {bottomTab === "terminal" && bottomOpen ? (
                <button type="button" className="btn btn-ghost btn-xs" onClick={openTerminalWindow}>Agent 终端</button>
              ) : null}
              {bottomTab === "changes" && bottomOpen && appliedChanges.length > 0 ? (
                <button
                  type="button"
                  className="btn btn-ghost btn-xs"
                  disabled={rollbackBusy}
                  title="把最近一次落盘（Apply 批）整体回滚到落盘前内容；Flux 不自动产生 git 提交"
                  onClick={() => void rollbackLast()}
                >
                  {rollbackBusy ? "回滚中…" : "回滚上一次"}
                </button>
              ) : null}
              {bottomOpen && bottomTab !== "terminal" ? (
                <button
                  type="button"
                  className="icon-btn sm"
                  title="刷新当前面板"
                  onClick={() => {
                    if (bottomTab === "changes") {
                      void loadChanges();
                      void loadRecovery();
                    } else if (bottomTab === "problems") {
                      void loadChanges();
                      void loadRecovery();
                      void loadTerminalProblems();
                    } else {
                      void loadTask(projectId);
                    }
                  }}
                >
                  ⟳
                </button>
              ) : null}
              {bottomOpen ? <button type="button" className="icon-btn sm" id="bpClose" aria-label="收起底部面板" title="收起底部面板" onClick={toggleBottom}>
                ×
              </button> : null}
            </div>
            <div className="bp-body">
              {bottomTab !== "terminal" ? renderBottom() : null}
              {terminalVisited ? (
                <Suspense fallback={bottomTab === "terminal" ? <div className="bp-empty" role="status">正在打开终端…</div> : null}>
                  <HumanTerminalPanel active={active && bottomOpen && bottomTab === "terminal" && !focusMode} />
                </Suspense>
              ) : null}
            </div>
          </div>
        </main>

        <div
          className={`agent-resize${agentClosed ? " is-hidden" : ""}`}
          title="拖动调整 Agent 面板宽度"
          onMouseDown={onAgentResizeDown}
        />

        <aside
          className="ide-agent"
          style={narrowIde ? undefined : ({ "--agent-w": `${agentWidth}px` } as CSSProperties)}
        >
          <div className="ag-head">
            <b>
              <span className="ag-ic">AI</span>{desktopMode ? "Flux AI" : "Agent"}
            </b>
            <span className={`pill sm${agentBusy || (taskBound && runningTask) ? " pill-run" : ""}`}>
              {taskBound ? (taskAgent?.spec.name ?? "任务对话") : agentBusy ? <><i className="dot" />执行中</> : dshReady ? "就绪" : "DSH 未启用"}
            </span>
            <span className="ag-head-gap" />
            <button
              type="button"
              className="icon-btn sm"
              title={taskBound ? "刷新任务对话" : "刷新运行时状态"}
              onClick={() => { if (taskBound) void loadTask(projectId); else void api.dshStatus().then(setDsh).catch(() => setDsh(null)); }}
            >
              ⟳
            </button>
            <button
              type="button"
              className="icon-btn sm"
              id="closeAgent"
              title={isMobile ? "关闭抽屉" : "收起面板"}
              onClick={() => {
                if (isMobile) setMPanel("none");
                else toggleAgent();
              }}
            >
              ×
            </button>
          </div>

          {desktopMode && task ? (
            <div className="ide-agent-task">
              <span title={task.description}>{task.bot_name || task.description}</span>
              <button type="button" className="link" onClick={onBackToSolo}>在 Solo 打开任务</button>
            </div>
          ) : null}
          <div className="ag-chat" ref={agentScrollRef}>
            {taskBound ? (
              <>
                <div className="ag-chat-head"><span>任务对话</span></div>
                {taskMessages.length === 0 && visibleStream.stages.length === 0 && !visibleStream.live ? <div className="ag-note">暂无任务消息。</div> : taskMessages.map((message) => (
                  <div key={message.id} className={`ag-turn is-${message.role === "user" ? "user" : "agent"}`}>
                    <div className="ag-turn-meta">{message.role === "user" ? "你" : message.role === "assistant" ? "Agent" : "Flux"}</div>
                    <div className="ag-bubble">{message.content}</div>
                  </div>
                ))}
                {visibleStream.stages.length > 0 || visibleStream.errors.length > 0 || visibleStream.live ? (
                  <div className="ag-turn is-agent ag-stream-turn">
                    <div className="ag-turn-meta">工作流</div>
                    <StreamTimeline snapshot={visibleStream} onStop={() => void stopStreamRun()} stopping={stopBusy} />
                  </div>
                ) : null}
              </>
            ) : <>
            <div className="ag-chat-head">
              <span>增量改码</span>
              <span className="ag-chat-sub">{dsh?.enabled ? `${dsh.provider}/${dsh.model}` : "DSH 运行时未启用"}</span>
              {agentTurns.length > 0 ? (
                <button type="button" className="link" onClick={clearAgentChat}>清空</button>
              ) : null}
            </div>
            {agentTurns.length === 0 ? (
              <div className="ag-note">
                这里一点一点改代码：每发一条指令就是一次真实的 DSH Run —— Agent 在同一个工作区里直接改，
                改动会以提案进入下方「变更」面板，等你审核后落盘。
              </div>
            ) : (
              agentTurns.map((turn) => (
                <div key={turn.id} className={`ag-turn is-${turn.role}`}>
                  <div className="ag-turn-meta">
                    {turn.role === "user" ? "你" : "Agent"}
                    {turn.status === "running" ? " · 执行中…" : null}
                    {turn.status === "failed" ? " · 失败" : null}
                    {turn.status === "stopped" ? " · 已停止" : null}
                    {turn.status === "done" && turn.durationMs ? ` · ${turn.durationMs.toFixed(1)}s` : null}
                  </div>
                  <div className="ag-bubble">{turn.text || (turn.status === "running" ? "正在执行…" : "")}</div>
                </div>
              ))
            )}
            </>}
          </div>

          {agentError ? <div className="ag-error">{agentError}</div> : null}

          <div className="ag-compose">
            <textarea
              aria-label="Agent 指令"
              className="ag-input"
              value={agentDraft}
              placeholder={taskBound ? "给当前任务补充说明…" : dshReady ? "描述这一小步要改什么…（Enter 发送 / Shift+Enter 换行）" : "DSH 运行时未启用，无法下发指令"}
              disabled={!agentInputReady}
              onChange={(event) => setAgentDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  void sendAgentInstruction();
                }
              }}
            />
            <div className="ag-compose-foot">
              <div className="ag-compose-controls s-compose-controls">
                <ComposerAttachmentMenu
                attachments={agentAttachments}
                onChange={setAgentAttachments}
                onOpenTools={() => document.querySelector<HTMLElement>(".ag-context summary")?.click()}
                modelSelect={<select
                  aria-label="模型来源"
                  className="ap-select"
                  value={builtin.selectedOffer ? "flux:" + builtin.selectedOffer.model : agentModel}
                  disabled={agentBusy || taskSending || builtin.loading}
                  onChange={(event) => {
                    const value = event.target.value;
                    if (value.startsWith("flux:")) builtin.setSelectedModel(value.slice(5));
                    else {
                      builtin.setSelectedModel("");
                      setAgentModel(value);
                      if (value) window.localStorage.setItem("flux.ide.agent.model", value);
                      else window.localStorage.removeItem("flux.ide.agent.model");
                    }
                  }}
                >
                  <option value="">默认模型</option>
                  {builtin.offers.map((offer) => <option key={offer.offerId} value={"flux:" + offer.model}>Flux · {offer.displayName}</option>)}
                  {agentModelGroups.map(([group, choices]) => <optgroup key={group} label={group}>{choices.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}</optgroup>)}
                </select>}
              />
              <PermissionModeSelect
                value={boundTask ? boundPermission : agentPermission}
                disabled={!agentInputReady || boundPermissionBusy}
                onChange={(next) => { if (boundTask) void changeBoundPermission(next); else changeAgentPermission(next); }}
              />
            </div>

              <span className="ag-compose-hint">
                {task ? `当前任务 ${task.id.slice(0, 8)}` : "未绑定任务 · DSH 直接在全局工作区改码"}
              </span>
              {!taskBound && agentBusy && agentRunId ? (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => void stopAgentRun()}>停止</button>
              ) : null}
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={!agentInputReady || !agentDraft.trim()}
                onClick={() => void sendAgentInstruction()}
              >
                <span aria-hidden="true">↑</span><span className="sr-only">发送</span>
              </button>
            </div>
          </div>

          <details className="ag-context">
            <summary>任务上下文 · 计划 {planSteps.length} 步 · 变更 {taskChanges.length} 项</summary>
          <div className="ag-scroll">
            {task ? (
              <>
                <div className="ag-card">
                  <div className="ag-id">
                    <span className="ag-logo">◆</span>
                    <div>
                      <b>{lastModel ? lastModel.model : "平台助手"}</b>
                      <i>{lastModel ? `${lastModel.provider} · 任务助手` : "任务助手"}</i>
                    </div>
                  </div>
                  <span className="ag-state">{runningTask ? "执行中" : task.status === "completed" ? "Agent 已结束" : "待命"}</span>
                </div>
                <div className="ag-status">
                  {task.status === "completed" ? "本轮执行已结束" : runningTask ? "正在按执行计划推进" : "等待下一步指令"}：
                  {task.description.split("\n")[0]}
                </div>
                <div className="ag-task">
                  <div className="ag-task-head">
                    <b>当前任务</b>
                    <button type="button" className="link" onClick={() => showBottom("flow")}>
                      查看完整日志 ›
                    </button>
                  </div>
                  <div className="ag-task-name">{task.description.split("\n")[0]}</div>
                </div>
                <div className="ag-sec-head">执行计划（{planSteps.length} 步）</div>
                {planSteps.length === 0 ? (
                  <div className="ag-note">助手还没有给出执行计划：在 Solo 里先发一条需求，澄清与计划会落库到这里。</div>
                ) : (
                  <ol className="ag-steps">
                    {planSteps.map((step, index) => (
                      <li key={`${index}-${step}`}>
                        <span className="s-ic">{index + 1}</span>
                        <span className="s-tx">{step}</span>
                        <span className="s-n">
                          {index + 1}/{planSteps.length}
                        </span>
                      </li>
                    ))}
                  </ol>
                )}
                <div className="ag-sec-head">变更提案（{taskChanges.length} 项）</div>
                {taskChanges.length === 0 ? (
                  <div className="ag-note">这个任务还没有产出文件改动。</div>
                ) : (
                  <ul className="ag-tools">
                    {taskChanges.map((change) => {
                      const badge = changeBadge(change);
                      return (
                        <li
                          key={change.id}
                          className="is-clickable"
                          onClick={() => {
                            if (desktopMode) openChange(change.id);
                            else if (isReviewableChange(change)) openReview(change);
                            else openFile(change.file_path);
                          }}
                          title={isReviewableChange(change) ? "打开审核 Diff" : "打开文件"}
                        >
                          <span className="tool-ic">✎</span>
                          <span className="tool-name">{change.file_path.split("/").pop()}</span>
                          <span className="tool-path">{change.file_path}</span>
                          <span className="tool-time">{badge.label}</span>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </>
            ) : (
              <div className="ag-note">
                还没有任务：在 Solo 提交需求后，助手回复、执行计划与文件改动都会出现在这里。细节数据来自
                GET /tasks 与 GET /agents。
              </div>
            )}
          </div>
          </details>
        </aside>

        <button
          type="button"
          className={`agent-collapsed${agentClosed ? "" : " is-hidden"}`}
          title="展开 Agent 面板"
          onClick={toggleAgent}
        >
          AI
        </button>
      </div>

      <footer className="ide-status">
        <div className="st-left">
          {!desktopMode ? (
            <button
              type="button"
              className="st-item st-link"
              title="切换项目"
              onClick={() => setProjectOpen(true)}
            >
              {projects.find((project) => project.id === projectId)?.name ?? "未登记项目"} <i>▾</i>
            </button>
          ) : null}
          <button
            type="button"
            className="st-item st-link"
            title="打开源代码管理面板"
            onClick={() => {
              setRailPanel("git");
              setFilesCollapsed(false);
              if (isMobile) setMPanel("files");
              void loadGit();
            }}
          >
            <span className="br-ic" />
            {branch ?? "未关联仓库"}
            {gitStatus && !gitStatus.clean ? ` (${gitStatus.files.length})` : ""}
          </button>
          <button
            type="button"
            className="st-item st-link"
            title="查看问题面板"
            onClick={() => showBottom("problems")}
          >
            问题 {problems.length}
          </button>
          <button
            type="button"
            className="st-item st-link"
            title="查看变更审核"
            onClick={() => {
              setChangesTabOpen(true);
              setActiveTab(CHANGES_TAB);
            }}
          >
            待审 {pendingChanges.length}
          </button>
          {failedChanges.length > 0 ? <span className="st-item t-err">失败 {failedChanges.length}</span> : null}
        </div>
        <div className="st-right">
          {activeTab && activeTab !== CHANGES_TAB ? (
            <>
              <span className="st-item">UTF-8</span>
              <span className="st-item">{activeFile?.content.includes("\r\n") ? "CRLF" : "LF"}</span>
              <span
                className={`st-item st-lsp is-${lspState.status}`}
                title={lspState.message ?? LSP_LABEL[lspState.status]}
              >
                <i className="dot" />
                {LSP_LABEL[lspState.status]}
              </span>
              <span className="st-item">{langLabel(activeTab)}</span>
            </>
          ) : (
            <span className="st-item">变更审核视图</span>
          )}
          {desktopMode && dsh?.enabled ? (
            <span className="st-item">{dsh.provider} / {dsh.model}</span>
          ) : null}
          {runningTask ? (
            <span className="st-item st-run">
              <i className="dot" />
              Agent 运行中
            </span>
          ) : (
            <span className="st-item">Agent 待命</span>
          )}
        </div>
      </footer>

      <button
        type="button"
        className={`focus-exit${focusMode ? "" : " is-hidden"}`}
        onClick={toggleFocus}
      >
        退出专注模式 <kbd>⌘\</kbd>
      </button>

      {active && reviewChange ? (
        <Modal open large title="变更提案审核" onClose={() => { if (!reviewBusy) setReviewId(null); }}>
            <div className="rv-sub">
              {reviewChange.file_path} · +{reviewChange.added_lines} −{reviewChange.removed_lines} ——{" "}
              {reviewChange.reason?.trim() || reviewChange.summary?.trim() || reviewChange.agent_source || "Agent 提案"}
              。写入工作区后会使用已配置的项目测试命令验证。
            </div>
            <ProposalVerification change={reviewChange} />
            {reviewError?.id === reviewChange.id ? <p className="proposal-rationale t-err" role="alert">{reviewError.message}</p> : null}
            <div className="rv-diff">
              <div className="diff-view">
                {parseUnifiedDiff(reviewChange.diff).map((row, index) => (
                  <div className={`dl ${row.kind}`} key={`${row.kind}-${index}`}>
                    <span className="lno old">{row.oldNo}</span>
                    <span className="lno new">{row.newNo}</span>
                    <span className="dc">{row.text}</span>
                  </div>
                ))}
              </div>
            </div>
            <label className="proposal-review-note">
              退回说明（可选）
              <textarea value={reviewNote} onChange={(event) => setReviewNote(event.target.value)} maxLength={1000} rows={2} placeholder="例如：这处配置改动超出了任务范围" />
            </label>
            <div className="rv-foot">
              <button
                type="button"
                className="btn btn-ghost"
                disabled={reviewBusy || !isReviewableChange(reviewChange)}
                onClick={() => {
                  setReviewBusy(true);
                  void runChangeAction(reviewChange, "reject", reviewNote.trim() || null).finally(() => setReviewBusy(false));
                }}
              >
                退回提案
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={reviewBusy || !isReviewableChange(reviewChange)}
                onClick={() => {
                  setReviewBusy(true);
                  void runChangeAction(reviewChange, "apply").finally(() => setReviewBusy(false));
                }}
              >
                {reviewBusy ? "处理中…" : "批准并落盘"}
              </button>
            </div>
        </Modal>
      ) : null}

      {active && recoveryItem ? (
        <Modal open large title="崩溃恢复 · 需要你确认" onClose={() => setRecoveryOpenId(null)}>
            <div className="rv-sub">
              {recoveryItem.file_path} —— {recoveryItem.note}
              {recoveryItem.disk_state === "deleted" ? "（文件已被外部删除）" : ""}
              {recoveryItem.backup_available ? "" : "（备份缺失，只能保持现状）"}
            </div>
            <div className="rv-diff">
              <div className="rec-3col">
                <div className="rec-col">
                  <h4>改动前原文（备份）</h4>
                  <pre>{recoveryItem.original_content || "（空文件）"}</pre>
                </div>
                <div className="rec-col">
                  <h4>当前磁盘内容</h4>
                  <pre>{recoveryItem.disk_content ?? "（文件不存在或非文本）"}</pre>
                </div>
                <div className="rec-col">
                  <h4>Flux 提案内容（未生效）</h4>
                  <pre>{recoveryItem.proposed_content || "（空文件）"}</pre>
                </div>
              </div>
            </div>
            <div className="rv-foot">
              <button
                type="button"
                className="btn btn-ghost"
                disabled={recoveryBusy}
                onClick={() => {
                  void resolveRecovery(recoveryItem, "keep");
                }}
              >
                {recoveryBusy ? "处理中…" : "保持现状"}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={recoveryBusy || !recoveryItem.backup_available}
                onClick={() => {
                  void resolveRecovery(recoveryItem, "cover");
                }}
              >
                覆盖备份
              </button>
            </div>
        </Modal>
      ) : null}

      {active && quickOpen ? (
        <Modal open large title="快速打开文件" onClose={() => setQuickOpen(false)}>
            <div className="quick-open-input">
              <span>⌕</span>
              <input
                autoFocus
                value={quickOpenQuery}
                placeholder="快速打开文件…"
                onChange={(event) => setQuickOpenQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") setQuickOpen(false);
                  if (event.key === "Enter" && quickOpenItems[0]) {
                    openFile(quickOpenItems[0]);
                    setQuickOpen(false);
                  }
                }}
              />
              <kbd>Esc</kbd>
            </div>
            <div className="quick-open-list">
              {quickOpenItems.length === 0 ? (
                <div className="quick-open-empty">没有匹配的文件。</div>
              ) : (
                quickOpenItems.map((path) => (
                  <button
                    type="button"
                    className={`quick-open-item${activeTab === path ? " is-active" : ""}`}
                    key={path}
                    onClick={() => { openFile(path); setQuickOpen(false); }}
                  >
                    <FileIcon kind={fileKind(path)} />
                    <span className="quick-open-path">{path}</span>
                  </button>
                ))
              )}
            </div>
        </Modal>
      ) : null}
      {active && projectOpen ? (
        <Modal open large title="切换项目" onClose={() => setProjectOpen(false)}>
            <div className="rv-sub">
              工作区根目录由服务端 FLUX_WORKSPACE_ROOT 决定；切换项目只会换掉任务与项目上下文
            </div>
            <div className="dialog-body">
              {projects.length === 0 ? (
                <div className="empty-note wide">还没有登记项目。</div>
              ) : (
                <ul className="tasks">
                  {projects.map((project) => (
                    <li
                      key={project.id}
                      className={project.id === projectId ? "is-active" : ""}
                      onClick={() => {
                        if (desktopWorkspace) desktopWorkspace.selectProject(project.id);
                        else setProjectId(project.id);
                        setProjectOpen(false);
                        toast(`已切换到项目「${project.name}」`);
                      }}
                    >
                      <div className="tk-main">
                        <b>{project.name}</b>
                        <i>{project.repository ?? "未登记仓库地址"}</i>
                      </div>
                      <span className="tk-time">{project.id.slice(0, 8)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
        </Modal>
      ) : null}
    </div>
  );
}
