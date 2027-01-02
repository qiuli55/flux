/**
 * API 客户端：只发同源 /api 请求（Vite 已把 /api 代理到后端，默认 127.0.0.1:8000，
 * 可用 FLUX_VITE_BACKEND_ORIGIN 覆盖，见 vite.config.ts）。
 *
 * 鉴权：已登录时带上账号云签发的 access token（`Authorization: Bearer`）；
 * 收到 401 先尝试续期一次再重放，续不动就交给 AuthGate 把用户送回登录页。
 *
 * 统一处理 {success, code, message, data, metadata} 信封：
 * - success=false 或 HTTP 非 2xx → 抛 ApiError（message 优先取后端原文）；
 * - 422 校验失败 → 提取 FastAPI 的 details（字段级），拼成可读文本。
 */
import { getAccessToken, getAuth, refreshAuth } from "./auth";
import { API_BASE } from "./base";
import type {
  AgentCreateRequest, AgentHandle, ApplyBatch, ApiKeyCreateRequest, ApiKeyEntry,
  ApiKeyUpdateRequest, BillingOverview, BillingPlan, BillingPrices, BillingRefreshResult, BillingRunUsage,
  CapabilityImportOutcome, CapabilityKind,
  CapabilityScanReport, Change,
  ChatMessageIn, ChatResult, ConfirmationItem, DecisionMode,
  DecisionOutcome, DshModels, DshRun, DshStatus, Envelope, FileContent, FileTree, GitCommit, GitStatus, HealthData,
  AgentCapability,
  AgentCapabilityPatch,
  AgentLifecycleJob,
  DesktopHostStatus,
  ArtifactItem,
  Automation,
  AutomationInput,
  AutomationRun,
  FileLibraryItem,
  IdeCatalog, IdeInstallResult, IdeSession,
  ImportedCapability, Installation, PermissionMode, RuntimeInventory, Project, ReadyData, RecoveryItem, ScanOutcome, SearchHit,
  ThinkingCapability, ThinkingLevel,
  SupervisorAssessResult, SupervisorDispatchOutcome, SupervisorDispatchThreadResult,
  SupervisorOverview, SupervisorPlanResult, SupervisorProcessResult, SupervisorProjectOverview,
  SupervisorReport, SupervisorSearchHit, SupervisorSettings, SupervisorStopResult,
  SupervisorTicket, SupervisorTimelineItem, SupervisorTrigger, SupervisorWatchdogResult, Task,
  TaskConfirmationOutcome, TaskMessage, TaskMessagePage, TaskPermissionModeOutcome,
  TaskHandoff, TaskReplyOutcome, TaskStartOutcome,
  AssistantPreferences, AssistantSettings, ConversationQueue, RunningMessageStrategy,
  TeamJob, TeamMember, TeamMessage, TeamSettings,
  TerminalEvent, TerminalSession,
  UploadedAttachment,
} from "./types";
import type { BotLink, FluxResolvedTask, PairedBotTarget } from "./botLinks";

export { API_BASE } from "./base";

export function terminalStreamUrl(sessionId: string, afterSeq = 0): string {
  const suffix = afterSeq > 0 ? `?after_seq=${encodeURIComponent(afterSeq)}` : "";
  return `${API_BASE}/terminal/sessions/${encodeURIComponent(sessionId)}/stream${suffix}`;
}

/**
 * 语言服务器 WebSocket 地址。
 *
 * 浏览器不能给 WebSocket 加 Authorization 头，鉴权靠同源 cookie（`flux_auth_token`）
 * 或后端对 loopback 的放行，见 flux/api/ws_auth.py。
 */
export function ideLspUrl(projectId: string, server: string, workspaceRoot?: string): string {
  const url = new URL(
    `${API_BASE}/ide/lsp/${encodeURIComponent(projectId)}${query({ server, workspace_root: workspaceRoot })}`,
    window.location.origin,
  );
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details: unknown;
  constructor(message: string, code: string, status: number, details?: unknown) {
    super(message); this.name = "ApiError"; this.code = code; this.status = status; this.details = details;
  }
}

function formatValidationDetails(details: unknown): string | null {
  if (!Array.isArray(details) || details.length === 0) return null;
  const lines = details.map((item) => {
    if (typeof item !== "object" || item === null) return null;
    const entry = item as { loc?: unknown; msg?: unknown };
    const loc = Array.isArray(entry.loc) ? entry.loc.slice(1).join(".") : "";
    const msg = typeof entry.msg === "string" ? entry.msg : "";
    return msg ? (loc ? `字段 ${loc}：${msg}` : msg) : null;
  }).filter((line): line is string => line !== null);
  return lines.length > 0 ? lines.join("；") : null;
}

async function send(method: string, path: string, body?: unknown, rawBody?: Blob, token = getAccessToken()): Promise<Response> {
  const blob = rawBody ?? (body instanceof Blob ? body : undefined);
  const headers: Record<string, string> = {};
  if (blob !== undefined) headers["Content-Type"] = blob.type || "application/octet-stream";
  else if (body !== undefined) headers["Content-Type"] = "application/json";
  if (
    typeof window !== "undefined" &&
    (window as Window & { fluxDesktop?: { isDesktop?: boolean } }).fluxDesktop?.isDesktop
  ) {
    headers["X-Flux-Desktop"] = "1";
  }
  if (token) headers["Authorization"] = `Bearer ${token}`;
  try {
    return await fetch(`${API_BASE}${path}`, {
      method,
      headers: Object.keys(headers).length > 0 ? headers : undefined,
      body: blob ?? (body !== undefined ? JSON.stringify(body) : undefined),
    });
  } catch {
    throw new ApiError("无法连接后端服务，请确认 Flux 后端已启动", "network_error", 0);
  }
}

async function sendWithRefresh(method: string, path: string, body?: unknown, rawBody?: Blob): Promise<Response> {
  const auth = getAuth();
  const response = await send(method, path, body, rawBody, auth?.accessToken ?? null);
  if (response.status !== 401 || !auth) return response;
  const renewed = await refreshAuth(auth);
  if (!renewed || getAuth()?.refreshToken !== renewed.refreshToken) return response;
  return send(method, path, body, rawBody, renewed.accessToken);
}

async function request<T>(method: string, path: string, body?: unknown, rawBody?: Blob): Promise<Envelope<T>> {
  const response = await sendWithRefresh(method, path, body, rawBody);
  let envelope: Envelope<T> | null = null;
  try { envelope = (await response.json()) as Envelope<T>; }
  catch { throw new ApiError(`后端返回了无法解析的响应（HTTP ${response.status}）`, "bad_response", response.status); }
  if (!response.ok || envelope.success === false) {
    const code = envelope.code || "unknown_error";
    // HTTPException 风格的错误体（{detail: "..."}）没有信封 message，此时同样要透出后端原文。
    const detail = (envelope as { detail?: unknown }).detail;
    let message = envelope.message
      || (typeof detail === "string" && detail.trim() ? detail : "")
      || `请求失败（HTTP ${response.status}）`;
    if (code === "validation_error") { const fieldText = formatValidationDetails(envelope.data); if (fieldText) message = `${message}：${fieldText}`; }
    throw new ApiError(message, code, response.status, envelope.data);
  }
  return envelope;
}

async function getData<T>(method: string, path: string, body?: unknown, rawBody?: Blob): Promise<T> { return (await request<T>(method, path, body, rawBody)).data; }
function query(params: Record<string, string | undefined>): string {
  const parts = Object.entries(params).filter((entry): entry is [string, string] => entry[1] !== undefined && entry[1] !== "").map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`);
  return parts.length > 0 ? `?${parts.join("&")}` : "";
}

export type SubscriptionProfile = { id: string; name: string; logged_in: boolean; models: string[] };
export type PaidMessageAuth = { grantId: string; clientMessageId: string; selectionRevision: number };
const profileQuery = (id?: string) => id ? "?profile_id=" + encodeURIComponent(id) : "";

export const api = {
  listBotLinkTargets: () => getData<PairedBotTarget[]>("GET", "/bot-links/targets"),
  createBotLink: (body: { task_id: string; target_id: string; fields: string[]; expires_in: number; client_request_id: string }) =>
    getData<BotLink>("POST", "/bot-links", body),
  deleteBotLink: (linkRef: string) => getData<{ revoked: boolean }>("DELETE", `/bot-links/${encodeURIComponent(linkRef)}`),
  resolveBotLink: (openRef: string) => getData<FluxResolvedTask>("POST", "/bot-links/resolve", { ref: openRef }),
  uploadAttachment: (file: Blob, name?: string) => {
    const fileName = name || ("name" in file && typeof (file as File).name === "string" ? (file as File).name : "") || "file";
    return getData<UploadedAttachment>(
      "POST",
      `/uploads${query({ name: fileName, mime: file.type || undefined })}`,
      undefined,
      file,
    );
  },
  health: () => getData<HealthData>("GET", "/health"),
  ready: () => getData<ReadyData>("GET", "/health/ready"),
  /** 统一 LLM 接口（主规格 §12.6）：未配置任何供应商时后端返回 ProviderNotConfiguredError */
  chat: (body: { messages: ChatMessageIn[]; model?: string; provider?: string; task_id?: string; project_id?: string }) =>
    getData<ChatResult>("POST", "/models/chat", body),
  getWorkspaceRoot: () => getData<{ root: string }>("GET", "/workspace/root"),
  createWorkspaceFile: (projectId: string, path: string, content = "") =>
    getData<{ path: string }>("POST", `/projects/${projectId}/files/file`, { path, content }),
  createWorkspaceDirectory: (projectId: string, path: string) =>
    getData<{ path: string }>("POST", `/projects/${projectId}/files/directory`, { path }),
  renameWorkspacePath: (projectId: string, path: string, newPath: string) =>
    getData<{ path: string }>("PATCH", `/projects/${projectId}/files`, { path, new_path: newPath }),
  deleteWorkspacePath: (projectId: string, path: string) =>
    getData<{ path: string }>("DELETE", `/projects/${projectId}/files`, { path }),
  listProjects: () => getData<Project[]>("GET", "/projects"),
  createProject: (body: { name: string; repository: string | null }) => getData<Project>("POST", "/projects", body),
  scanProject: (projectId: string) => getData<ScanOutcome>("POST", `/projects/${projectId}/scan`, { record: true }),
  listFiles: (projectId: string, options?: { path?: string; depth?: number }) => getData<FileTree>("GET", `/projects/${projectId}/files${query({ path: options?.path, depth: options?.depth?.toString() })}`),
  readFile: (projectId: string, path: string) => getData<FileContent>("GET", `/projects/${projectId}/files/content${query({ path })}`),
  /** 覆写既有文件；后端要求 env=local 且桌面端头（send() 会自动带 X-Flux-Desktop） */
  saveFile: (projectId: string, path: string, content: string) =>
    getData<FileContent>("PUT", `/projects/${projectId}/files/content`, { path, content }),
  searchWorkspace: (projectId: string, search: string, options?: { path?: string; caseSensitive?: boolean; regex?: boolean; maxResults?: number }) =>
    getData<SearchHit[]>("GET", `/projects/${projectId}/search${query({
      q: search,
      path: options?.path,
      case_sensitive: options?.caseSensitive ? "true" : undefined,
      regex: options?.regex ? "true" : undefined,
      max_results: options?.maxResults?.toString(),
    })}`),
  replaceWorkspaceSearch: (
    projectId: string,
    queryText: string,
    replacement: string,
    options?: { path?: string; caseSensitive?: boolean; regex?: boolean },
  ) =>
    getData<{ files: string[]; replacements: number; truncated: boolean }>(
      "POST",
      `/projects/${projectId}/search/replace`,
      {
        query: queryText,
        replacement,
        path: options?.path,
        case_sensitive: options?.caseSensitive ?? false,
        regex: options?.regex ?? false,
      },
    ),
  listChanges: (status?: string) => getData<Change[]>("GET", `/workspace/changes${query({ status })}`),
  getChange: (changeId: string) => getData<Change>("GET", `/workspace/changes/${changeId}`),
  accept: (changeIds: string[]) => getData<Change[]>("POST", "/workspace/accept", { change_ids: changeIds }),
  apply: (changeIds: string[]) => getData<Change[]>("POST", "/workspace/apply", { change_ids: changeIds }),
  reject: (changeIds: string[], reason: string | null) => getData<Change[]>("POST", "/workspace/reject", { change_ids: changeIds, reason }),
  listRollbackableBatches: () => getData<ApplyBatch[]>("GET", "/workspace/apply-batches?recent=1"),
  rollbackChange: (changeId: string) => getData<Change>("POST", `/workspace/changes/${changeId}/rollback`),
  rollbackBatch: (batchId: string) => getData<ApplyBatch>("POST", `/workspace/apply-batches/${batchId}/rollback`),
  listRecovery: () => getData<RecoveryItem[]>("GET", "/workspace/recovery"),
  resolveRecovery: (changeId: string, action: "cover" | "keep") => getData<Change>("POST", "/workspace/recovery/resolve", { change_id: changeId, action }),
  gitStatus: () => getData<GitStatus>("GET", "/git/status"),
  gitStage: (paths: string[]) => getData<GitStatus>("POST", "/git/stage", { paths }),
  gitUnstage: (paths: string[]) => getData<GitStatus>("POST", "/git/unstage", { paths }),
  gitCommit: (body: { message: string; change_ids: string[]; paths?: string[] }) => getData<GitCommit>("POST", "/git/commit", body),
  listAgents: () => getData<AgentHandle[]>("GET", "/agents"),
  createAgent: (body: AgentCreateRequest) => getData<AgentHandle>("POST", "/agents", body),
  listInstallations: () => getData<Installation[]>("GET", "/installations"),
  scanInstallations: () => getData<Installation[]>("POST", "/installations/scan"),
  runtimeInventory: () => getData<RuntimeInventory>("GET", "/runtime-updates/inventory"),
  connectInstallation: (body: { agent?: string; all?: boolean }) => getData<Installation | Installation[]>("POST", "/installations/connect", body),
  removeInstallation: (name: string) => getData<{ agent: string; removed: boolean }>("DELETE", `/installations/${name}`),
  listCapabilities: (kind?: CapabilityKind) => getData<ImportedCapability[]>("GET", `/capabilities${query({ kind })}`),
  scanCapabilities: () => getData<CapabilityScanReport>("POST", "/capabilities/scan"),
  importCapability: (body: { kind: string; name: string; decision?: "keep" | "replace" }) =>
    getData<CapabilityImportOutcome>("POST", "/capabilities/import", body),
  dshStatus: () => getData<DshStatus>("GET", "/dsh/status"),
  /** 起一次 DSH Run：instruction 必填；session_id 复用即同一会话（留空由后端生成）；
   *  agent_id 指定执行者（留空 = 内置 DSH） */
  startDshRun: (
    instruction: string,
    sessionId?: string,
    agentId?: string | null,
    model?: string,
    keyId?: string | null,
    permissionMode?: PermissionMode,
    thinkingLevel?: ThinkingLevel,
    taskId?: string | null,
    paid?: { grantId: string; clientMessageId: string; model: string; offerId: string; priceVersion: string; selectionRevision: number },
    attachmentIds: string[] = [],
  ) =>
    getData<DshRun>("POST", "/dsh/runs", {
      instruction,
      ...(sessionId ? { session_id: sessionId } : {}),
      ...(agentId ? { agent_id: agentId } : {}),
      ...(model ? { model } : {}),
      ...(keyId ? { key_id: keyId } : {}),
      ...(permissionMode ? { permission_mode: permissionMode } : {}),
      ...(thinkingLevel ? { thinking_level: thinkingLevel } : {}),
      ...(taskId ? { task_id: taskId } : {}),
      ...(paid ? { model_source: "flux", model: paid.model, offer_id: paid.offerId, price_version: paid.priceVersion, grant_id: paid.grantId, client_message_id: paid.clientMessageId, selection_revision: paid.selectionRevision } : {}),
      attachment_ids: attachmentIds,
    }),
  getDshModels: () => getData<DshModels>("GET", "/dsh/models"),
  getCommerceCatalog: (runtime: string) => getData<unknown>("GET", `/commerce/catalog${query({ runtime, mode: "normal" })}`),
  getCommerceCapabilities: () => getData<unknown>("GET", "/commerce/capabilities"),
  /** 思考档位能力（后端是唯一权威：是否支持、可用档位、不支持的中文原因）。 */
  getThinkingCapability: (runtime: string, model = "") =>
    getData<ThinkingCapability>(
      "GET",
      `/agent-runtime/thinking${query({ runtime, model })}`,
    ),
  /** 执行 Agent 官方安装器生命周期（仅桌面端；Web 会被后端中文拒绝）。 */
  installAgent: (agent: string) =>
    getData<AgentLifecycleJob>("POST", `/agent-lifecycle/${encodeURIComponent(agent)}/install`),
  upgradeAgent: (agent: string) =>
    getData<AgentLifecycleJob>("POST", `/agent-lifecycle/${encodeURIComponent(agent)}/upgrade`),
  uninstallAgent: (agent: string) =>
    getData<AgentLifecycleJob>(
      "POST",
      `/agent-lifecycle/${encodeURIComponent(agent)}/uninstall`,
      { confirm: true },
    ),
  getAgentLifecycleJob: (jobId: string) =>
    getData<AgentLifecycleJob>(
      "GET",
      `/agent-lifecycle/jobs/${encodeURIComponent(jobId)}`,
    ),
  getDshRun: (runId: string) => getData<DshRun>("GET", `/dsh/runs/${encodeURIComponent(runId)}`),
  listDshRuns: () => getData<DshRun[]>("GET", "/dsh/runs"),
  interruptDshRun: (runId: string) =>
    getData<DshRun>("POST", `/dsh/runs/${encodeURIComponent(runId)}/interrupt`),
  listTasks: (options?: { projectId?: string; status?: string; limit?: number }) => getData<Task[]>("GET", `/tasks${query({ project_id: options?.projectId, status: options?.status, limit: options?.limit?.toString() })}`),
  createTask: (body: {
    description: string;
    project_id: string | null;
    decision_mode?: DecisionMode;
    /** 新建对话的初始权限模式；留空由后端按「正常」处理 */
    permission_mode?: PermissionMode;
    /** 新建对话的思考档位；仅在该 runtime + 模型支持时传 */
    thinking_level?: ThinkingLevel;
    agent_id?: string | null;
    model?: string | null;
    model_source?: "native" | "byok" | "flux";
    offer_id?: string;
    price_version?: string;
    selection_revision?: number;
    grant_id?: string;
    key_id?: string | null;
    source_ref?: string;
    attachment_ids?: string[];
    client_request_id?: string;
    client_message_id?: string;
    /** bot 自定义名称（对话即 bot） */
    bot_name?: string | null;
    avatar_shape?: string;
    avatar_color?: string;
    /** false = 只建空 bot，不立刻调度执行；建 bot 必须传 false */
    start?: boolean;
  }) => getData<Task>("POST", "/tasks", body),
  getTask: (taskId: string) => getData<Task>("GET", `/tasks/${taskId}`),
  /** 团队模式：子 Agent 池配置（单例行） */
  getTeamSettings: () => getData<TeamSettings>("GET", "/team/settings"),
  updateTeamSettings: (members: TeamMember[], maxParallel: number) =>
    getData<TeamSettings>("PUT", "/team/settings", { members, max_parallel: maxParallel }),
  /** 对话级团队模式开关 */
  setTeamMode: (taskId: string, enabled: boolean) =>
    getData<{ task_id: string; team_mode: boolean }>(
      "POST",
      `/team/tasks/${encodeURIComponent(taskId)}/team-mode`,
      { enabled },
    ),
  /** 一次对话内的团队协同记录（含子任务快照与汇总） */
  listTeamJobs: (taskId: string) =>
    getData<TeamJob[]>("GET", `/team/tasks/${encodeURIComponent(taskId)}/jobs`),
  /** Swarm 消息板 */
  listTeamMessages: (jobId: string) =>
    getData<TeamMessage[]>("GET", `/team/jobs/${encodeURIComponent(jobId)}/messages`),
  /** 给 worker 追加指令：写板 + 唤醒目标（all 广播或 member task_id） */
  steerTeamJob: (jobId: string, instruction: string, target = "all") =>
    getData<{ resumed: string[]; already_running: string[] }>(
      "POST",
      `/team/jobs/${encodeURIComponent(jobId)}/steer`,
      { instruction, target },
    ),
  async createTaskHandoff(taskId: string): Promise<TaskHandoff> {
    const handoff = await getData<TaskHandoff>("POST", `/tasks/${encodeURIComponent(taskId)}/handoff`, {});
    if (handoff?.schema_version !== 2) {
      throw new ApiError("请将当前设备的 Flux 更新到支持上下文交接的版本", "context_upgrade_required", 200);
    }
    const context = handoff.package;
    if (context?.schema_version !== 2 || context.task_id !== taskId
      || typeof context.source_revision !== "string" || !context.source_revision.trim()
      || typeof handoff.source_ref !== "string" || !handoff.source_ref.trim()
      || typeof handoff.preview !== "string" || !handoff.preview.trim()) {
      throw new ApiError("服务端返回的交接记录不完整，请重试", "invalid_context_handoff", 200);
    }
    return handoff;
  },
  /** 执行 Agent 附加能力（R5）：按 Agent 独立存储；缺行后端返回默认值。 */
  listAgentCapabilities: () => getData<AgentCapability[]>("GET", "/agent-capabilities"),
  getAgentCapability: (agent: string) =>
    getData<AgentCapability>("GET", `/agent-capabilities/${encodeURIComponent(agent)}`),
  updateAgentCapability: (agent: string, body: AgentCapabilityPatch) =>
    getData<AgentCapability>("PUT", `/agent-capabilities/${encodeURIComponent(agent)}`, body),
  applyAllAgentCapabilities: (body: AgentCapabilityPatch) =>
    getData<AgentCapability[]>("POST", "/agent-capabilities/apply-all", body),
  /** 桌面宿主在线状态（R8）：Web 端只读；不在线时工具返回中文「需要电脑」。 */
  getDesktopStatus: () => getData<DesktopHostStatus>("GET", "/desktop/status"),
  /** 自动化（R6）：列表 / 创建 / 编辑 / 删除 / 立即运行 / 运行历史。 */
  listAutomations: () => getData<Automation[]>("GET", "/automations"),
  createAutomation: (body: AutomationInput) => getData<Automation>("POST", "/automations", body),
  getAutomation: (automationId: string) =>
    getData<Automation>("GET", `/automations/${encodeURIComponent(automationId)}`),
  updateAutomation: (automationId: string, body: Partial<AutomationInput>) =>
    getData<Automation>("PATCH", `/automations/${encodeURIComponent(automationId)}`, body),
  deleteAutomation: (automationId: string) =>
    getData<Automation & { deleted: boolean }>(
      "DELETE",
      `/automations/${encodeURIComponent(automationId)}`,
    ),
  runAutomation: (automationId: string) =>
    getData<AutomationRun>("POST", `/automations/${encodeURIComponent(automationId)}/run`),
  listAutomationRuns: (automationId: string) =>
    getData<AutomationRun[]>("GET", `/automations/${encodeURIComponent(automationId)}/runs`),
  /** 只读文件库（R7）：没有 rename/delete/move/save-as 接口。 */
  listFileLibrary: (options?: {
    type?: string;
    source?: string;
    agent?: string;
    q?: string;
    since?: string;
    until?: string;
  }) =>
    getData<FileLibraryItem[]>("GET", `/file-library${query(options ?? {})}`),
  getFileLibraryItem: (fileId: string) =>
    getData<FileLibraryItem>("GET", `/file-library/${encodeURIComponent(fileId)}`),
  /** 预览是文件流，不走统一 JSON 信封；带鉴权头取回 Blob。 */
  async previewFileLibrary(fileId: string): Promise<Blob> {
    const response = await send("GET", `/file-library/${encodeURIComponent(fileId)}/preview`);
    if (!response.ok) {
      let detail = "";
      try {
        const body = (await response.json()) as { message?: string; detail?: string };
        detail = body.message || body.detail || "";
      } catch {
        detail = "";
      }
      throw new ApiError(
        detail || `无法预览该文件（HTTP ${response.status}）`,
        "file_preview_failed",
        response.status,
      );
    }
    return response.blob();
  },
  /** 创作列表：复用已有 /artifacts（只读投影 + 已发布产物）。 */
  listArtifacts: () => getData<ArtifactItem[]>("GET", "/artifacts"),
  getArtifactContent: (id: string) =>
    getData<{ content?: string | null }>("GET", `/artifacts/${encodeURIComponent(id)}`),
  downloadDeliveredFile: async (id: string, index: number, name: string) => {
    const response = await sendWithRefresh("GET", `/deliveries/${encodeURIComponent(id)}/files/${index}?download=true`);
    if (!response.ok) {
      throw new ApiError(`无法下载交付文件（HTTP ${response.status}）`, "download_failed", response.status);
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = name.split(/[\\/]/).at(-1) || "flux-delivery";
    document.body.append(link);
    try {
      link.click();
    } finally {
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
    }
  },
  async listTaskMessages(taskId: string, options?: { limit?: number; before?: number }): Promise<TaskMessagePage> {
    const envelope = await request<TaskMessage[]>("GET", `/tasks/${taskId}/messages${query({ limit: options?.limit?.toString(), before: options?.before?.toString() })}`);
    return { items: envelope.data, hasMore: Boolean(envelope.metadata?.has_more) };
  },
  sendTaskMessage: (
    taskId: string,
    content: string,
    paidOrAttachments?: PaidMessageAuth | string[],
    attachmentsOrClientId?: string[] | string,
    clientMessageId?: string,
  ) => {
    const isAttachmentArg = Array.isArray(paidOrAttachments);
    const paid = isAttachmentArg ? undefined : paidOrAttachments;
    const attachmentIds = isAttachmentArg
      ? paidOrAttachments
      : (Array.isArray(attachmentsOrClientId) ? attachmentsOrClientId : []);
    const resolvedClientMessageId = isAttachmentArg
      ? (typeof attachmentsOrClientId === "string" ? attachmentsOrClientId : undefined)
      : (paid?.clientMessageId ?? clientMessageId);
    return getData<TaskReplyOutcome>("POST", `/tasks/${taskId}/messages`, {
      content,
      attachment_ids: attachmentIds,
      ...(resolvedClientMessageId ? { client_message_id: resolvedClientMessageId } : {}),
      ...(paid ? { model_source: "flux", grant_id: paid.grantId, selection_revision: paid.selectionRevision } : {}),
    });
  },
  continueTask: (
    taskId: string,
    content: string,
    failedChangeId?: string,
    paidOrAttachments?: PaidMessageAuth | string[],
    attachmentsOrClientId?: string[] | string,
    clientMessageId?: string,
  ) => {
    const isAttachmentArg = Array.isArray(paidOrAttachments);
    const paid = isAttachmentArg ? undefined : paidOrAttachments;
    const attachmentIds = isAttachmentArg
      ? paidOrAttachments
      : (Array.isArray(attachmentsOrClientId) ? attachmentsOrClientId : []);
    const resolvedClientMessageId = isAttachmentArg
      ? (typeof attachmentsOrClientId === "string" ? attachmentsOrClientId : undefined)
      : (paid?.clientMessageId ?? clientMessageId);
    return getData<TaskReplyOutcome>("POST", `/tasks/${taskId}/continue`, {
      content,
      failed_change_id: failedChangeId,
      attachment_ids: attachmentIds,
      ...(resolvedClientMessageId ? { client_message_id: resolvedClientMessageId } : {}),
      ...(paid ? { model_source: "flux", grant_id: paid.grantId, selection_revision: paid.selectionRevision } : {}),
    });
  },
  getAssistantSettings: () => getData<AssistantSettings>("GET", "/tasks/assistant-settings"),
  updateAssistantSettings: (preferences: AssistantPreferences) =>
    getData<AssistantSettings>("PUT", "/tasks/assistant-settings", preferences),
  getTaskQueue: (taskId: string) => getData<ConversationQueue>("GET", `/tasks/${taskId}/pending`),
  enqueueTaskMessage: (
    taskId: string,
    content: string,
    mode: RunningMessageStrategy,
    clientMessageId: string,
    attachmentIds: string[] = [],
  ) => getData<{ seq: number }>("POST", `/tasks/${taskId}/pending`, {
    content,
    mode,
    client_message_id: clientMessageId,
    attachment_ids: attachmentIds,
  }),
  withdrawTaskMessage: (taskId: string, seq: number) =>
    getData<unknown>("DELETE", `/tasks/${taskId}/pending/${seq}`),
  switchTaskAgent: (taskId: string, agentId: string) =>
    getData<Task & { queued: boolean; target_agent: string }>("POST", `/tasks/${taskId}/agent`, { agent_id: agentId }),
  startTask: (taskId: string, confirmation?: ConfirmationItem[], paid?: { grantId: string; clientMessageId: string }) =>
    getData<TaskStartOutcome>(
      "POST",
      `/tasks/${taskId}/start`,
      { ...(confirmation ? { confirmation } : {}), ...(paid ? { grant_id: paid.grantId, client_message_id: paid.clientMessageId } : {}) },
    ),
  setDecisionMode: (taskId: string, mode: DecisionMode) =>
    getData<Task>("POST", `/tasks/${taskId}/decision-mode`, { mode }),
  /** 切换任务级权限模式；响应里的 permission_mode 是权威值（后端可能因引擎不支持而中文拒绝） */
  setPermissionMode: (taskId: string, mode: PermissionMode) =>
    getData<TaskPermissionModeOutcome>(
      "POST",
      `/tasks/${taskId}/permission-mode`,
      { mode },
    ),
  /** 切换任务级思考档位；不支持时后端中文拒绝，响应里的 thinking_level 是权威值 */
  setThinkingLevel: (taskId: string, level: ThinkingLevel) =>
    getData<Task & { previous_level: ThinkingLevel; effective_from: string }>(
      "POST",
      `/tasks/${taskId}/thinking-level`,
      { level },
    ),
  /** ChatGPT / Codex 账号（订阅通道）：状态、设备码登录、轮询、退出 */
  subscriptionProfiles: (kind: "codex" | "claude") =>
    getData<SubscriptionProfile[]>("GET", `/${kind}-account/profiles`),
  createSubscriptionProfile: (kind: "codex" | "claude", name: string) =>
    getData<SubscriptionProfile>("POST", `/${kind}-account/profiles`, { name }),
  getCodexAccount: (profile?: string) => getData<Record<string, unknown>>("GET", "/codex-account" + profileQuery(profile)),
  startCodexLogin: (profile?: string) => getData<Record<string, unknown>>("POST", "/codex-account/login" + profileQuery(profile)),
  getCodexLogin: (loginId: string, profile?: string) =>
    getData<Record<string, unknown>>("GET", `/codex-account/login/${encodeURIComponent(loginId)}` + profileQuery(profile)),
  logoutCodex: (profile?: string) => getData<Record<string, unknown>>("POST", "/codex-account/logout" + profileQuery(profile)),
  /** Claude Code 订阅：状态、setup-token 登录、轮询、授权码、退出 */
  getClaudeAccount: (profile?: string) => getData<Record<string, unknown>>("GET", "/claude-account" + profileQuery(profile)),
  startClaudeLogin: (profile?: string) => getData<Record<string, unknown>>("POST", "/claude-account/login" + profileQuery(profile)),
  getClaudeLogin: (loginId: string, profile?: string) =>
    getData<Record<string, unknown>>("GET", `/claude-account/login/${encodeURIComponent(loginId)}` + profileQuery(profile)),
  submitClaudeCode: (loginId: string, code: string, profile?: string) =>
    getData<Record<string, unknown>>(
      "POST",
      `/claude-account/login/${encodeURIComponent(loginId)}/code` + profileQuery(profile),
      { code },
    ),
  logoutClaude: (profile?: string) => getData<Record<string, unknown>>("POST", "/claude-account/logout" + profileQuery(profile)),
  updateTaskConfirmation: (taskId: string, items: ConfirmationItem[]) =>
    getData<TaskConfirmationOutcome>("PUT", `/tasks/${taskId}/confirmation`, { items }),
  cancelTask: (taskId: string) => getData<Task>("POST", `/tasks/${taskId}/cancel`),
  /** 密钥库：列表只含掩码与元数据，明文只进 create/update 的请求体 */
  listApiKeys: () => getData<ApiKeyEntry[]>("GET", "/keys"),
  createApiKey: (body: ApiKeyCreateRequest) => getData<ApiKeyEntry>("POST", "/keys", body),
  updateApiKey: (keyId: string, body: ApiKeyUpdateRequest) =>
    getData<ApiKeyEntry>("PATCH", `/keys/${encodeURIComponent(keyId)}`, body),
  deleteApiKey: (keyId: string) =>
    getData<{ deleted: boolean; key_id: string }>("DELETE", `/keys/${encodeURIComponent(keyId)}`),
  chooseDecision: (
    taskId: string,
    body: { decision_id: string; action: "choose" | "reject"; option?: string; note?: string },
  ) => getData<DecisionOutcome>("POST", `/tasks/${taskId}/decisions/choose`, body),
  replyTask: (taskId: string, body: { content: string }) => getData<TaskReplyOutcome>("POST", `/tasks/${taskId}/reply`, body),
  confirmTask: (taskId: string, body: { confirmation_id: string; approved: boolean }) => getData<TaskConfirmationOutcome>("POST", `/tasks/${taskId}/confirm`, body),
  decideTask: (taskId: string, body: { decision: DecisionMode }) => getData<DecisionOutcome>("POST", `/tasks/${taskId}/decision`, body),
  listConfirmations: (taskId: string) => getData<ConfirmationItem[]>("GET", `/tasks/${taskId}/confirmations`),
  listTerminalSessions: () => getData<TerminalSession[]>("GET", "/terminal/sessions"),
  getTerminalSession: (sessionId: string) =>
    getData<TerminalSession>("GET", `/terminal/sessions/${encodeURIComponent(sessionId)}`),
  runTerminalCommand: (sessionId: string, command: string) =>
    getData<TerminalEvent>("POST", `/terminal/sessions/${encodeURIComponent(sessionId)}/commands`, { command }),
  listHumanTerminalSessions: () => getData<TerminalSession[]>("GET", "/terminal/pty/sessions"),
  getHumanTerminalSession: (sessionId: string) =>
    getData<TerminalSession>("GET", `/terminal/pty/sessions/${encodeURIComponent(sessionId)}`),
  createHumanTerminalSession: () =>
    getData<TerminalSession>("POST", "/terminal/pty/sessions"),
  stopHumanTerminalSession: (sessionId: string, force = false) =>
    getData<TerminalSession>(
      "POST",
      `/terminal/pty/sessions/${encodeURIComponent(sessionId)}/stop`,
      { force },
    ),
  createTerminalSession: (body?: { workspace_root?: string }) => getData<TerminalSession>("POST", "/terminal/sessions", body),
  stopTerminalSession: (id: string, force = false) => getData<TerminalSession>("POST", `/terminal/sessions/${id}/stop`, { force }),
  terminalEvents: (id: string, after?: number) => getData<TerminalEvent[]>("GET", `/terminal/sessions/${id}/events${query({ after_seq: after?.toString() })}`),
  /** 成本中心：plans 返回所有套餐与各窗口的额度视图，refresh=true 时顺带拉官方快照 */
  billingPlans: (refresh = false) => getData<BillingOverview>("GET", `/billing/plans${query({ refresh: refresh ? "true" : undefined })}`),
  billingUsage: (plan: string, refresh = false) => getData<BillingPlan>("GET", `/billing/usage${query({ plan, refresh: refresh ? "true" : undefined })}`),
  billingRunUsage: (runId: string) => getData<BillingRunUsage>("GET", `/billing/runs/${encodeURIComponent(runId)}`),
  billingRefresh: (plan?: string) => getData<BillingRefreshResult>("POST", `/billing/refresh${query({ plan })}`),
  /** 官方 API 价目表（每 100 万 token；CNY 条目已给换算率，由前端展示） */
  billingPrices: () => getData<BillingPrices>("GET", "/billing/prices"),
  /** IDE：语言服务器清单 + 语言目录 + 扩展名/文件名映射 */
  ideLanguages: () => getData<IdeCatalog>("GET", "/ide/languages"),
  installLanguageServer: (serverId: string) =>
    getData<IdeInstallResult>("POST", `/ide/languages/${encodeURIComponent(serverId)}/install`),
  ideSessions: () => getData<IdeSession[]>("GET", "/ide/sessions"),
  stopIdeSession: (server: string, workspaceRoot?: string) =>
    getData<{ server: string; stopped: boolean }>(
      "POST",
      `/ide/sessions/stop${query({ server, workspace_root: workspaceRoot })}`,
    ),
  /** 助理（Supervisor）：观察回放、人工重判、规划派发、工单、报告、时间线、设置 */
  supervisorOverview: (limit = 20) =>
    getData<SupervisorOverview>("GET", `/supervisor/overview${query({ limit: limit.toString() })}`),
  supervisorObservations: (options?: { limit?: number; status?: string }) =>
    getData<SupervisorTrigger[]>(
      "GET",
      `/supervisor/observations${query({ limit: options?.limit?.toString(), status: options?.status })}`,
    ),
  supervisorObservation: (id: string) =>
    getData<SupervisorTrigger>("GET", `/supervisor/observations/${encodeURIComponent(id)}`),
  supervisorAssess: (id: string) =>
    getData<SupervisorAssessResult>("POST", `/supervisor/observations/${encodeURIComponent(id)}/assess`),
  supervisorPlan: (id: string, dispatch = false) =>
    getData<SupervisorPlanResult>(
      "POST",
      `/supervisor/observations/${encodeURIComponent(id)}/plan${query({ dispatch: dispatch ? "true" : undefined })}`,
    ),
  supervisorTickets: (options?: { threadId?: string; limit?: number }) =>
    getData<SupervisorTicket[]>(
      "GET",
      `/supervisor/tickets${query({ thread_id: options?.threadId, limit: options?.limit?.toString() })}`,
    ),
  supervisorTicket: (id: string) =>
    getData<SupervisorTicket>("GET", `/supervisor/tickets/${encodeURIComponent(id)}`),
  supervisorReports: (limit = 50) =>
    getData<SupervisorReport[]>("GET", `/supervisor/reports${query({ limit: limit.toString() })}`),
  supervisorTimeline: (options?: { threadId?: string; projectId?: string; limit?: number }) =>
    getData<SupervisorTimelineItem[]>(
      "GET",
      `/supervisor/timeline${query({
        thread_id: options?.threadId,
        project_id: options?.projectId,
        limit: options?.limit?.toString(),
      })}`,
    ),
  supervisorProject: (projectId: string, limit = 50) =>
    getData<SupervisorProjectOverview>(
      "GET",
      `/supervisor/projects/${encodeURIComponent(projectId)}${query({ limit: limit.toString() })}`,
    ),
  supervisorSearch: (q: string, limit = 20) =>
    getData<SupervisorSearchHit[]>("GET", `/supervisor/search${query({ q, limit: limit.toString() })}`),
  supervisorWatchdog: (limit = 50) =>
    getData<SupervisorWatchdogResult>(
      "POST",
      `/supervisor/watchdog${query({ limit: limit.toString() })}`,
    ),
  supervisorProcess: (limit = 10) =>
    getData<SupervisorProcessResult>(
      "POST",
      `/supervisor/process${query({ limit: limit.toString() })}`,
    ),
  supervisorSettings: () => getData<SupervisorSettings>("GET", "/supervisor/settings"),
  updateSupervisorSettings: (
    body: Partial<
      Pick<
        SupervisorSettings,
        | "accept_mode"
        | "model_provider"
        | "model_name"
        | "max_tickets_per_thread"
        | "max_ticket_depth"
        | "max_concurrent_runs"
      >
    >,
  ) => getData<SupervisorSettings>("PUT", "/supervisor/settings", body),
  supervisorDispatchThread: (threadId: string) =>
    getData<SupervisorDispatchThreadResult>(
      "POST",
      `/supervisor/threads/${encodeURIComponent(threadId)}/dispatch`,
    ),
  supervisorDispatchTicket: (ticketId: string) =>
    getData<SupervisorDispatchOutcome>(
      "POST",
      `/supervisor/tickets/${encodeURIComponent(ticketId)}/dispatch`,
    ),
  supervisorRetryTicket: (ticketId: string) =>
    getData<SupervisorDispatchOutcome>(
      "POST",
      `/supervisor/tickets/${encodeURIComponent(ticketId)}/retry`,
    ),
  supervisorStopTicket: (ticketId: string, note = "") =>
    getData<SupervisorStopResult>(
      "POST",
      `/supervisor/tickets/${encodeURIComponent(ticketId)}/stop`,
      { note },
    ),
};
