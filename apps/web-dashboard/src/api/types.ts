/**
 * 后端统一响应体与各接口的响应类型。
 *
 * 所有取值均对齐冻结的 docs/openapi.json 与后端 `to_dict()`：
 * 统一响应体为 {success, code, message, data, metadata}（主规格 §12.10 裁决 A6）。
 */

/** 后端统一响应体。 */
export interface Envelope<T> {
  success: boolean;
  code: string;
  message: string;
  data: T;
  metadata?: Record<string, unknown>;
}

/** GET /api/v1/health */
export interface HealthData {
  status: string;
  app: string;
  env: string;
}

/** GET /api/v1/health/ready */
export interface ReadyData {
  database: boolean;
  providers: string[];
  agents: number;
}

/** 项目实体（GET /api/v1/projects） */
export interface Project {
  id: string;
  name: string;
  repository: string | null;
  metadata: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

/** Project Scanner 产出的项目画像（scan 响应中的 profile） */
export interface ProjectProfile {
  root: string;
  languages: string[];
  primary_language: string | null;
  frameworks: string[];
  package_manager: string | null;
  manifests: string[];
  entry_points: string[];
  test_commands: string[];
  build_commands: string[];
  git_repository: boolean;
  git_branch: string | null;
  structure: string[];
  files_scanned: number;
  truncated: boolean;
}

/** Project Brain 记忆条目 */
export interface MemoryEntry {
  id: string;
  project_id: string;
  section: string;
  content: string;
  metadata: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

/** POST /api/v1/projects/{id}/scan */
export interface ScanOutcome {
  profile: ProjectProfile;
  recorded: MemoryEntry[];
}

/**
 * 工作区文件树的一个条目（GET /api/v1/projects/{id}/files）。
 *
 * `path` 是相对工作区根的 POSIX 路径；目录的 size 恒为 null。
 * 该工作区根由后端 FLUX_WORKSPACE_ROOT 决定，与 project_id 无关
 * （project_id 只做存在性校验）。
 */
export interface FileEntry {
  path: string;
  name: string;
  kind: "dir" | "file";
  size: number | null;
  modified_at: string;
}

/** GET /api/v1/projects/{id}/files 的 data（metadata.count 为条目数） */
export interface FileTree {
  root: string;
  path: string;
  entries: FileEntry[];
  truncated: boolean;
}

/** GET /api/v1/projects/{id}/files/content 的 data：size 是文件真实字节数 */
export interface SearchHit {
  path: string;
  line: number;
  column: number;
  text: string;
}
export interface FileContent {
  path: string;
  content: string;
  size: number;
  truncated: boolean;
}

/** 提案状态机（主规格 §7.2；expired 为文档 P0-02 的失效终态；rolled_back 为 P1-2 回滚终态） */
export type ChangeStatus =
  | "pending"
  | "accepted"
  | "applying"
  | "rejected"
  | "applied"
  | "failed"
  | "expired"
  | "rolled_back";

/** 变更语义（P1-1）：create 新建 / modify 修改 / delete 删除 */
export type ChangeKind = "create" | "modify" | "delete";

export interface ChangeVerification {
  batch_id: string;
  status: "passed" | "failed" | "skipped" | "interrupted" | "blocked";
  note?: string;
  command?: string;
  exit_code?: number;
  timed_out?: boolean;
  output?: string;
  output_truncated?: boolean;
  rollback?: "restored" | "incomplete";
}

/** Virtual Workspace 提案（GET /api/v1/workspace/changes） */
export interface Change {
  id: string;
  project_id: string | null;
  task_id: string | null;
  group_id: string | null;
  file_path: string;
  /** 变更语义：delete 时 proposed_content 为 null，diff 为整文件移除 */
  kind: ChangeKind;
  original_hash: string;
  original_content: string;
  proposed_content: string;
  diff: string;
  added_lines: number;
  removed_lines: number;
  hunks: number;
  reason: string | null;
  summary: string | null;
  agent_source: string | null;
  status: ChangeStatus;
  backup_path: string | null;
  apply_error: string | null;
  verification?: ChangeVerification | null;
  rejection_reason?: string | null;
  expires_at: string | null;
  expired_reason: string | null;
  /** 崩溃恢复挂起项的人工决策结果：null = 待决策，cover / keep = 已处理 */
  recovery_resolution: string | null;
}

/** 挂起项的磁盘状态：modified 内容被外部改动 / deleted 文件被外部删除 / not_file 路径不是普通文件 / unknown 看不了盘 */
export type RecoveryDiskState = "modified" | "deleted" | "not_file" | "unknown";

/**
 * 待人工决策的崩溃恢复项（P0-1 §2.2）：
 * 崩溃后目标内容既非原文也非提案内容（或文件被外部删除）时不再自动处理，转为人工决策。
 */
export interface RecoveryItem {
  change_id: string;
  batch_id: string;
  file_path: string;
  /** 备份里的改动前原文 */
  original_content: string;
  /** 当前磁盘真实内容；文件不存在或非文本时为 null */
  disk_content: string | null;
  /** Flux 原本要写入的提案内容 */
  proposed_content: string;
  /** 备份是否可用：false 时不能选「覆盖备份」 */
  backup_available: boolean;
  disk_state: RecoveryDiskState;
  /** 触发挂起的原因说明 */
  note: string;
  detected_at: string | null;
}

/** Apply 批状态（P0-1 事务日志 / P1-2 回滚） */
export type ApplyBatchStatus =
  | "in_progress"
  | "applied"
  | "failed"
  | "recovered"
  | "needs_attention"
  | "rolled_back";

/** 一次 Apply（apply_many 调用）的事务日志（GET /api/v1/workspace/apply-batches） */
export interface ApplyBatch {
  id: string;
  status: ApplyBatchStatus;
  /** 本批包含的 change id（有序），回滚按逆序执行 */
  change_ids: string[];
  phase: string;
  backup_root: string | null;
  error: string | null;
  recovery_note: string | null;
  created_at: string | null;
  finished_at: string | null;
}

/** 单个文件的 Git 状态（git status --porcelain 的一行） */
export interface GitFileStatus {
  path: string;
  index_status: string;
  worktree_status: string;
  original_path: string | null;
  staged: boolean;
  untracked: boolean;
}

/** GET /api/v1/git/status */
export interface GitStatus {
  branch: string | null;
  detached: boolean;
  clean: boolean;
  files: GitFileStatus[];
}

/** POST /api/v1/git/commit */
export interface GitCommit {
  sha: string;
  short_sha: string;
  message: string;
  files: string[];
}

/** Agent 规格（§5.1 三组字段 + 执行它的 runtime） */
export interface AgentSpec {
  name: string;
  role: string;
  model_provider: string;
  model_name: string;
  description: string;
  skills: string[];
  tools: string[];
  permissions: string[];
  /** 执行该 Agent 的 runtime：dsh（内置，缺省）/ codex / opencode（P2-1 §6.2） */
  runtime?: string;
  /** 该 runtime 的原生可选模型 */
  models?: string[];
  /** 未设置任务级覆盖时该 runtime 会用的默认模型 */
  model?: string;
  /** 密钥库中该 runtime 可用的模型 */
  key_models?: KeyModelOption[];
  execution_backend?: string;
  runtime_source?: string;
  sdk_version?: string;
  sdk_ready?: boolean;
}

/** 密钥库中一个可用模型（GET /agents 的 spec.key_models） */
export interface KeyModelOption {
  key_id: string;
  key_name: string;
  provider: string;
  provider_title: string;
  model: string;
}

/** GET /api/v1/agents 返回的 Agent 句柄 */
export interface AgentHandle {
  id: string;
  state: string;
  execution_count: number;
  last_error: string | null;
  spec: AgentSpec;
  task_id: string | null;
}

/** Capability 权限项（主规格 §5.5） */
export type Capability = "file.read" | "file.write" | "terminal.execute";

/** POST /api/v1/agents 的请求体 */
export interface AgentCreateRequest {
  name: string;
  role: string;
  model_provider: string;
  model_name: string;
  description: string;
  permissions: Capability[];
  /** 缺省 dsh；接入 codex/opencode 后可用它让该 Agent 走对应 CLI（P2-1 §6.2） */
  runtime?: string;
}

/**
 * 本机 CLI Agent 的安装与接入事实（GET /api/v1/installations）。
 *
 * 与 Agent 档案分离：这里是"这台机器上装了什么、接没接进来"，
 * 档案（AgentHandle）是"是谁、能做什么"。
 */
export interface Installation {
  id: string;
  /** adapter 名（codex / opencode） */
  name: string;
  adapter: string;
  /** NOT_INSTALLED / DISCOVERED / VERIFIED / CONNECTED / READY */
  status: string;
  executable: string | null;
  path: string | null;
  version: string | null;
  source: string;
  /** ok / missing / unknown */
  auth_status: string;
  capabilities: string[];
  detail: Record<string, unknown>;
}

export interface RuntimeInventoryItem {
  runtime_id: string;
  management: "bundled" | "managed" | "external" | "unavailable";
  execution_backend: "dsh" | "sdk" | "legacy_cli" | "none";
  runtime_state: "ready" | "missing" | "disabled" | "broken" | "unsupported" | "unknown";
  auth_state: string;
  active_release_id: string | null;
  sdk_version: string | null;
  adapter_version: string | null;
  generation: number;
  catalog_state: string;
  update_state: string;
  checked_at: string;
  last_execution_at: string | null;
  last_execution_version: string | null;
  allowed_actions: string[];
  reason_codes: string[];
  cli_version: string | null;
  cli_path: string | null;
  recommended_release_id: string | null;
}

export interface RuntimeInventory {
  node_id: string;
  manager_api: number;
  catalog_state: string;
  catalog_revision: number;
  checked_at: string;
  items: RuntimeInventoryItem[];
}

/**
 * 任务状态机（主规格 §5.1 + 文档 §5）：
 * pending → running → 终态 completed / failed / cancelled；
 * manual 决策模式下运行中撞上决策点会停在 waiting_for_user_decision（用户选完回到 running）。
 */
export type TaskStatus =
  | "pending"
  | "running"
  | "waiting_for_user_decision"
  | "completed"
  | "failed"
  | "cancelled";

/** 任务级决策策略（文档 §5）：auto = AI 按默认方案自决，manual = 遇决策点停下等用户 */
export type DecisionMode = "auto" | "manual";

/** 对话级权限模式（与后端 flux.enums.PermissionMode 一致） */
export const PERMISSION_MODE_VALUES = [
  "plan",
  "normal",
  "full",
  "unattended",
] as const;
export type PermissionMode = (typeof PERMISSION_MODE_VALUES)[number];

/** localStorage / 请求参数里的字符串是否是可识别的权限模式。 */
export function isPermissionMode(value: unknown): value is PermissionMode {
  return (
    typeof value === "string" &&
    (PERMISSION_MODE_VALUES as readonly string[]).includes(value)
  );
}

/** 思考档位（与后端 flux.core.agent_runtime.thinking 一致）。 */
export const THINKING_LEVEL_VALUES = ["none", "low", "medium", "high"] as const;
export type ThinkingLevel = (typeof THINKING_LEVEL_VALUES)[number];

export const THINKING_LEVEL_LABELS: Record<ThinkingLevel, string> = {
  none: "关闭",
  low: "低",
  medium: "中",
  high: "高",
};

/** localStorage / 请求参数里的字符串是否是可识别的思考档位。 */
export function isThinkingLevel(value: unknown): value is ThinkingLevel {
  return (
    typeof value === "string" &&
    (THINKING_LEVEL_VALUES as readonly string[]).includes(value)
  );
}

/** GET /agent-runtime/thinking：后端对「runtime + 模型」是否支持档位的权威结论。 */
export interface ThinkingLevelOption {
  value: ThinkingLevel;
  label: string;
  available: boolean;
}

export interface ThinkingCapability {
  runtime: string;
  model: string;
  supported: boolean;
  levels: ThinkingLevelOption[];
  default: ThinkingLevel;
  /** 不支持 / 部分可用时的中文说明 */
  reason: string;
  /** 档位 → 原生参数的可读副本（用于核对「高」与「关闭」确实不同） */
  native: Record<string, string>;
}

/** GET/POST /agent-lifecycle：官方安装器任务（日志可轮询）。 */
export interface AgentLifecycleJob {
  job_id: string;
  agent: string;
  action: "install" | "upgrade" | "uninstall";
  source: string;
  command: string;
  status: "running" | "succeeded" | "failed";
  logs: string[];
  error: string;
  exit_code: number | null;
  started_at: number;
  finished_at: number | null;
  settled: boolean;
}

/** 需求确认的一项：六个固定维度之一（文档 P0-06） */
export interface ConfirmationItem {
  label: string;
  value: string;
}

/** 任务上保存的需求确认卡（items 恒为六维度，actor 记录最后一版是谁定的） */
export interface TaskConfirmation {
  items: ConfirmationItem[];
  actor: "assistant" | "user";
  updated_at: string;
}

/** 一个候选方案 */
export interface DecisionOption {
  label: string;
  description: string | null;
  impact: string | null;
  recommended: boolean;
}

/** 决策点状态（文档 §5） */
export type DecisionStatus = "pending" | "auto_resolved" | "resolved" | "rejected";

/** 一条决策点记录（tasks.decisions 的元素，也是 pending_decision 的结构） */
export interface DecisionRecord {
  id: string;
  question: string;
  context: string | null;
  options: DecisionOption[];
  recommendation: string | null;
  mode: DecisionMode;
  status: DecisionStatus;
  chosen: string | null;
  note: string | null;
  raised_at: string;
  resolved_at: string | null;
}

/** 任务实体（M0 冻结 7 键 + created_at + Solo 生命周期字段） */
export interface Task {
  id: string;
  description: string;
  status: TaskStatus;
  priority: number;
  agent_id: string | null;
  pending_agent_id?: string | null;
  project_id: string | null;
  result: string | null;
  created_at: string;
  decision_mode: DecisionMode;
  /** 对话级权限模式：输入栏旁选择器与「执行 Agent」默认设置共用这四个取值 */
  permission_mode: PermissionMode;
  /** 思考档位：作用于下一轮执行；由 runtime + 模型决定是否可用 */
  thinking_level?: ThinkingLevel;
  confirmation: TaskConfirmation | null;
  /** 决策点历史（含已决与待决） */
  decisions: DecisionRecord[];
  /** 当前正等用户选择的那条决策点；没有则为 null */
  pending_decision: DecisionRecord | null;
  /** 该任务触发的 DSH Run；未开始执行为 null */
  run_id: string | null;
  /** 任务级模型覆盖；null = 用所属 Agent 的默认模型 */
  model?: string | null;
  model_source?: "native" | "byok" | "flux";
  offer_id?: string | null;
  price_version?: string | null;
  selection_revision?: number | null;
  /** 任务级模型来自哪条 key 库条目；null = 原生模型 */
  api_key_id?: string | null;
  /** 对话即 bot：自定义 bot 名称；null = 用需求首行兜底 */
  bot_name?: string | null;
  /** bot 头像形状（见 components/group/BotAvatar.tsx 的 AVATAR_SHAPES） */
  avatar_shape?: string;
  /** bot 头像颜色（见 AVATAR_COLORS） */
  avatar_color?: string;
  /** 会话启动时的执行 Agent 附加能力快照（R5）；旧数据为空对象 */
  agent_capabilities?: Partial<
    Record<
      | "report_progress"
      | "pop_choices"
      | "builtin_browser"
      | "desktop_control"
      | "create_automations",
      boolean
    >
  >;
  /** 自动化运行任务的工作目录 / 来源（R6） */
  workspace_root?: string | null;
  automation_id?: string | null;
  /** 对话级团队模式：开启后主 Agent 可用 team.spawn 派子任务协同 */
  team_mode?: boolean;
}

/** 团队模式子 Agent 配置（GET/PUT /team/settings 的 members 项） */
export interface TeamMember {
  agent_id: string;
  model: string;
  key_id: string;
  label: string;
  enabled: boolean;
}

export interface TeamSettings {
  members: TeamMember[];
  max_parallel: number;
  updated_at: string | null;
}

/** 一次团队协同里的子任务快照（team.spawn 时写入） */
export interface TeamJobMember {
  task_id: string;
  agent_id: string;
  model: string;
  label: string;
  title: string;
}

export interface TeamJob {
  id: string;
  parent_task_id: string;
  status: "running" | "completed" | "failed" | string;
  members: TeamJobMember[];
  summary: string | null;
  finished_at: string | null;
  created_at: string | null;
  /** 汇总前是否追加 verifier 校验 */
  verify?: boolean;
  /** 验证者结论原文；否定结论会把 job 标为 failed */
  verdict?: string | null;
}

/** Swarm 消息板消息（GET /team/jobs/{id}/messages） */
export interface TeamMessage {
  id: string;
  job_id: string;
  author: "coordinator" | "user" | string;
  target: string;
  body: string;
  created_at: string | null;
}

/** 密钥库条目（GET /api/v1/keys）：永远不含明文/密文 */
export interface ApiKeyEntry {
  id: string;
  name: string;
  provider: string;
  base_url: string;
  anthropic_base_url?: string;
  wire_api: string;
  models: string[];
  key_hint: string;
  enabled: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface ApiKeyCreateRequest {
  name: string;
  provider: "deepseek" | "openai" | "openai_compatible" | "anthropic";
  base_url?: string;
  anthropic_base_url?: string;
  api_key: string;
  models: string[];
  wire_api?: string;
  enabled?: boolean;
}

export interface ApiKeyUpdateRequest {
  name?: string;
  provider?: "deepseek" | "openai" | "openai_compatible" | "anthropic";
  base_url?: string;
  anthropic_base_url?: string;
  api_key?: string;
  models?: string[];
  wire_api?: string;
  enabled?: boolean;
}

/** GET /api/v1/dsh/models：dsh 的原生模型 + 密钥库中 DeepSeek 协议的模型 */
export interface DshModels {
  models: string[];
  model: string;
  key_models: KeyModelOption[];
}

/** 助手回复里落库的结构化负载（模型元信息 / 待补充问题 / 需求确认 / 执行计划） */
export interface TaskMessagePayload {
  schema_version?: number;
  model?: {
    provider: string;
    model: string;
    usage: Record<string, number>;
    latency_ms: number;
  };
  /** 仍需用户补充的问题（模型没给出时该键不落库） */
  questions?: string[];
  /** 需求确认六维度（模型没给出时该键不落库） */
  confirmation?: ConfirmationItem[];
  /** 历史数据里的旧字段，保留兼容渲染 */
  clarify?: { label: string; value: string }[];
  steps?: string[];
  /** kind=screenshot 的消息：分享范围内的真实 PNG（data_url，不落独立文件） */
  data_url?: string;
  width?: number;
  height?: number;
  /** 截图来源：agent-browser（Agent 浏览器）/ desktop-share（用户分享范围） */
  source?: "agent-browser" | "desktop-share" | string;
  /** 来源说明（窗口标题 / 屏幕名称 / 页面标题） */
  label?: string;
  /** Agent 浏览器截图时的页面地址 */
  url?: string;
}

/** 任务对话消息（GET /api/v1/tasks/{id}/messages） */
export interface TaskMessage {
  id: string;
  task_id: string;
  seq: number;
  role: "user" | "assistant";
  kind: string;
  content: string;
  payload: TaskMessagePayload | null;
  created_at: string;
}

/** 一段消息 + 是否还有更早的（分页游标是任务内自增的 seq） */
export interface TaskHandoff {
  schema_version: 2;
  package: {
    schema_version: 2;
    task_id: string;
    source_revision: string;
  };
  source_ref: string;
  preview: string;
}

export interface TaskMessagePage {
  items: TaskMessage[];
  hasMore: boolean;
}

/** POST /api/v1/tasks/{id}/messages 的 data */
export interface TaskReplyOutcome {
  task: Task;
  messages: TaskMessage[];
}

/** 已上传、可随下一条消息发送的附件。 */
export interface UploadedAttachment {
  id: string;
  name: string;
  size: number;
  mime?: string;
  path?: string;
}

export type RunningMessageStrategy = "queue" | "soft_priority";

export interface AssistantPreferences {
  source: string;
  model: string;
  task_agent_id: string | null;
  task_model: string;
  task_key_id: string | null;
  running_message_strategy: RunningMessageStrategy;
}

export interface AssistantSettings {
  preferences: AssistantPreferences;
}

export interface WaitingMessage {
  seq: number;
  client_message_id: string;
  mode: "queue" | "soft_priority" | string;
  state: string;
  withdrawable: boolean;
}

export interface ConversationQueue {
  supported: boolean;
  items: WaitingMessage[];
}

/** PUT /api/v1/tasks/{id}/confirmation 的 data（确认卡刷新 + 一条 kind=confirmation 的用户消息） */
export interface TaskConfirmationOutcome {
  task: Task;
  message: TaskMessage;
}

/** POST /api/v1/tasks/{id}/start 的 data（DSH Run 摘要用 run_id/status 即可展示） */
export interface TaskStartOutcome {
  task: Task;
  run: { run_id: string; status: string };
  message: TaskMessage | null;
}

/** POST /api/v1/tasks/{id}/permission-mode 的 data（任务投影 + 切换元信息） */
export interface TaskPermissionModeOutcome extends Task {
  previous_mode: PermissionMode;
  /** 执行中的 Run 按启动时模式跑完；新模式从下一轮 / 下一条消息生效 */
  effective_from: "next_run" | "next_message";
}

/** POST /api/v1/tasks/{id}/decisions/choose 的 data */
export interface DecisionOutcome {
  task: Task;
  decision: DecisionRecord;
  message: TaskMessage;
}

/* ---------- Agent Terminal Console（doc/AGENT_TERMINAL_CONSOLE.md） ---------- */

/** 终端会话状态（terminal_sessions.status） */
export type TerminalSessionStatus = "active" | "stopped" | "closed";

/** 命令来源：AI 还是 USER（§5 要求两者在输出中必须明确区分） */
export type TerminalSourceKind = "ai" | "user";

/** 终端事件类型（§8 事件模型，取值同后端 TerminalEventKind） */
export type TerminalEventKind =
  | "terminal.session.created"
  | "terminal.command.started"
  | "terminal.output"
  | "terminal.command.finished"
  | "terminal.command.failed"
  | "terminal.stop.requested"
  | "terminal.process.terminated"
  | "terminal.session.closed";

/** GET /api/v1/terminal/sessions */
export type TerminalSessionKind = "agent" | "human";

export interface TerminalSession {
  id: string;
  run_id: string | null;
  workspace_root: string;
  kind: TerminalSessionKind;
  status: TerminalSessionStatus;
  next_seq: number;
  created_at: string | null;
  finished_at: string | null;
}

/** 终端事件：SSE 帧 data 与 GET /events 的元素同构 */
export interface TerminalEvent {
  id: string;
  session_id: string;
  seq: number;
  kind: TerminalEventKind;
  source: TerminalSourceKind;
  command: string | null;
  chunk: string | null;
  exit_code: number | null;
  created_at: string | null;
}

/* ---------- Capabilities / Skills（GET/POST /api/v1/capabilities） ---------- */

/** 能力类别：Agent 档案、Skill 能力包、Connector 连接器 */
export type CapabilityKind = "agent" | "skill" | "connector";

/** 已导入的能力记录（GET /api/v1/capabilities） */
export interface ImportedCapability {
  id: string;
  kind: string;
  name: string;
  source: string;
  version: string | null;
  fingerprint: string;
  spec: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

/** 扫描候选：一个可被导入的能力（含被拦截项与拦截原因） */
export interface CapabilityCandidate {
  kind: string;
  name: string;
  source: string;
  status: "ok" | "blocked";
  spec: Record<string, unknown> | null;
  findings: { field: string; reason: string }[];
}

/** 扫描时每个来源目录的读取结果 */
export interface CapabilitySourceReport {
  path: string;
  kind: string;
  status: "scanned" | "missing" | "unreadable" | "invalid";
  candidates: number;
}

/** POST /api/v1/capabilities/scan 的 data */
export interface CapabilityScanReport {
  candidates: CapabilityCandidate[];
  sources: CapabilitySourceReport[];
  summary: { total: number; ok: number; blocked: number };
}

/** POST /api/v1/capabilities/import 的 data */
export interface CapabilityImportOutcome {
  outcome: "imported" | "unchanged" | "kept" | "replaced";
  id: string;
  kind: string;
  name: string;
  version: string | null;
}

/* ---------- DSH 运行时状态（GET /api/v1/dsh/status） ---------- */

/** 当前 DSH 运行时配置快照，诊断页用它展示引擎与 MCP 接线 */
export interface DshStatus {
  enabled: boolean;
  home: string;
  workspace: string;
  provider: string;
  model: string;
  mcp: {
    enabled: boolean;
    url: string;
    server_name: string;
    agent_name: string;
    agent_id: string;
  };
}

/* ---------- DSH Run（POST /api/v1/dsh/runs） ---------- */

/** 一次 Run 的权威状态（后端 DshRunStatus 落库后的字符串形态，统一按小写比对待） */
export type DshRunLifecycle =
  | "pending"
  | "starting"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "timeout"
  | "interrupted";

/** 一条被压扁的 DSH 通知：前端只消费 event_type / text / finish_reason */
export interface DshRunEvent {
  method?: string;
  session_id?: string;
  event_type: string | null;
  text?: string | null;
  finish_reason?: string | null;
  run_id: string;
}

/**
 * 一次 DSH Agent Run 的对外快照（GET /dsh/runs、GET /dsh/runs/{run_id}）。
 * 增量改码靠它：instruction 一条一条下发，session_id 复用即同一会话。
 */
export interface DshRun {
  run_id: string;
  session_id: string;
  instruction: string;
  status: string;
  final_response: string;
  finish_reason: string | null;
  error: string | null;
  events: DshRunEvent[];
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
  cancel_requested: boolean;
  pid: number | null;
  pgid: number | null;
  timeout_kind: string | null;
  agent_id: string | null;
  /** 该 Run 归属的任务；独立起 Run 时为 null */
  task_id: string | null;
  /** 本轮权限模式（Run 启动时的快照） */
  permission_mode: PermissionMode;
  /** 本轮思考档位（Run 启动时的快照；后端不支持时为 none） */
  thinking_level?: ThinkingLevel;
  last_state_change_at: string | null;
}

/** POST /api/v1/models/chat 的请求消息（role 与后端 ChatMessageIn 同口径） */
export interface ChatMessageIn {
  role: "system" | "user" | "assistant";
  content: string;
}

/** POST /api/v1/models/chat 的 token 用量 */
export interface ChatUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}

/** POST /api/v1/models/chat 的 data（cost 为 null 表示该供应商未配置计价，不臆造金额） */
export interface ChatResult {
  content: string;
  provider: string;
  model: string | null;
  usage: ChatUsage;
  cost: number | null;
  latency_ms: number;
}

/* ---------------- 计费 / 额度（/api/v1/billing） ---------------- */

/** 额度闸门等级：ok 正常 / warning 告警 / exceeded 超额 / unknown 数据不足 / disabled 计费关闭 */
export type BillingLevel = "ok" | "warning" | "exceeded" | "unknown" | "disabled";

/** 一次额度闸门判定（对应后端 GateDecision.to_dict） */
export interface BillingGate {
  plan_key: string;
  level: BillingLevel;
  percent: number | null;
  window_key: string;
  message: string;
  enforce: boolean;
  fallback_model: string;
  blocked: boolean;
  /** 判定所依据的账号指纹（空 = 本机未识别账号） */
  account_key: string;
}

/** 本地账本在某个窗口内的合计 */
export interface BillingTotals {
  records: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  total_tokens: number;
  cost: number;
}

/** 官方额度快照（采集失败时 error 有值、其余字段可能为 null） */
export interface BillingOfficialWindow {
  plan_key: string;
  /** 快照归属账号（空 = 本机未识别账号） */
  account_key?: string;
  window_key: string;
  used: number | null;
  quota: number | null;
  percent: number | null;
  unit: string;
  status: string;
  resets_at: string | null;
  fetched_at: string | null;
  source: string;
  error: string | null;
}

/** 云端「全部设备」合计（跨设备归集；未启用或还没同步时为 null） */
export interface BillingCloudTotals {
  /** 回显的汇总键（plan|account|window） */
  key?: string;
  plan_key?: string;
  account_key?: string;
  since?: string;
  records: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  total_tokens: number;
  cost: number;
  /** 该窗口内有上传记录的设备数 */
  devices: number;
  last_at: string | null;
}

/** 套餐的一个额度窗口：本地账本 + 官方快照 */
export interface BillingWindow {
  key: string;
  label: string;
  since: string;
  local: BillingTotals;
  official: BillingOfficialWindow | null;
  /** 账号下所有设备上传后的合计（含本机） */
  cloud?: BillingCloudTotals | null;
}

/** 套餐下单个账号的视图（同一套餐换过 key 时会有多份） */
export interface BillingAccount {
  /** 账号指纹（sha256(凭据)[:8]；空 = 本机未识别账号） */
  key: string;
  label: string;
  /** 是否本机当前凭据对应的账号 */
  is_current: boolean;
  gate: BillingGate;
  windows: BillingWindow[];
}

/** 单套餐视图（对应后端 _plan_view 的返回） */
export interface BillingPlan {
  key: string;
  label: string;
  vendor: string;
  /** 多个前缀拼好的展示串（`claude / anthropic`） */
  model_prefix: string;
  /** 归因前缀（模型 id 第一段）；空 = 不按模型归因 */
  model_prefixes?: string[];
  /** 模型不带前缀时按 runtime 归因（如 codex → Codex 订阅） */
  runtime_ids?: string[];
  official_source: string;
  fallback_model: string;
  /** 本机当前账号指纹（顶层 gate / windows 都是它的口径） */
  account_key?: string;
  /** 该套餐出现过的所有账号（当前账号排第一） */
  accounts?: BillingAccount[];
  gate: BillingGate;
  windows: BillingWindow[];
}

/** GET /api/v1/billing/plans 的 data */
export interface BillingOverview {
  enabled: boolean;
  enforce: boolean;
  alert_percent: number;
  block_percent: number;
  /** 官方快照刷新周期（秒）；超过这个时长前端标记为「可能过期」 */
  refresh_seconds?: number;
  /** 自定义套餐文件路径（~ 未展开）；空 = 只用内置套餐 */
  plans_file?: string;
  /** 跨设备归集状态（各设备把本地账本增量上传到账号云） */
  cloud?: {
    enabled: boolean;
    /** 最近一次成功拉取云端合计的时刻 */
    synced_at: string | null;
    error: string;
  };
  plans: BillingPlan[];
}

/** 一条官方价目（每 100 万 token；currency 可能是 CNY） */
export interface BillingPrice {
  model: string;
  vendor: string;
  input: number;
  output: number;
  cache_read: number;
  cache_write: number;
  currency: string;
  off_peak_multiplier: number | null;
  source: string;
  note: string;
}

/** GET /api/v1/billing/prices 的 data */
export interface BillingPrices {
  /** 价目基准日期（官方页面核对日期） */
  as_of: string;
  cny_per_usd: number;
  prices: BillingPrice[];
}

/** 一条用量明细（usage_records） */
export interface BillingRecord {
  id: string;
  provider: string;
  model: string;
  plan_key: string | null;
  /** 套餐账号指纹（空 = 未识别账号） */
  account_key?: string;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  total_tokens: number;
  cost: number | null;
  run_id: string | null;
  task_id: string | null;
  agent_id: string | null;
  occurred_at: string | null;
}

/** GET /api/v1/billing/runs/{run_id} 的 data */
export interface BillingRunUsage {
  run_id: string;
  totals: BillingTotals;
  records: BillingRecord[];
}

/** POST /api/v1/billing/refresh 的 data */
export interface BillingRefreshResult {
  results: Array<{
    plan_key: string;
    /** 本次采集归属的本机账号指纹 */
    account_key?: string;
    source: string;
    refreshed: boolean;
    rows: number;
    error: string | null;
  }>;
}

/** 一个语言服务器的静态描述（GET /api/v1/ide/languages） */
export interface IdeServer {
  id: string;
  name: string;
  languages: string[];
  command: string[];
  install: string[] | null;
  install_hint: string;
  description: string;
  homepage: string;
  available: boolean;
  executable: string | null;
}

/** 一种语言 → 推荐服务器（GET /api/v1/ide/languages） */
export interface IdeLanguage {
  id: string;
  label: string;
  /** 推荐服务器 id；该语言没有服务器时为 null */
  server: string | null;
  server_name: string | null;
  available: boolean;
  /** 所有候选服务器 id，按优先级排序 */
  servers: string[];
}

/** GET /api/v1/ide/languages 的 data */
export interface IdeCatalog {
  servers: IdeServer[];
  languages: IdeLanguage[];
  /** 扩展名 → languageId，例如 ".py" → "python" */
  extensions: Record<string, string>;
  /** 小写文件名 → languageId，例如 "dockerfile" → "dockerfile" */
  filenames: Record<string, string>;
}

/** GET /api/v1/ide/sessions 里的一项：常驻语言服务器进程 */
export interface IdeSession {
  server: string;
  workspace_root: string;
  /** 当前挂在这个进程上的 WebSocket 连接数 */
  clients: number;
  /** 距离上次活动的秒数（30 分钟空闲会被回收） */
  idle_seconds: number;
}

/** POST /api/v1/ide/languages/{id}/install 的 data */
export interface IdeInstallResult {
  server: string;
  command: string[];
  exit_code: number | null;
  ok: boolean;
  output: string;
  available: boolean;
}

/* ---------------- 助理（Supervisor） ---------------- */

/** 准入模式：off 只落库；observe 只判断不派活；auto 判断通过后自动规划派发。 */
export type AcceptMode = "off" | "observe" | "auto";

/** 一次判断的结论；unavailable 表示判断层没跑成（与 ignore 不同）。 */
export type SupervisorDecision = "accept" | "stop" | "ignore" | "unavailable";

/** 事件处理状态。 */
export type TriggerStatus = "received" | "gated" | "assessed" | "queued" | "planned" | "ignored";

/** 工单阶段（由 task / assignment / report 事实派生，不落库）。 */
export type TicketStage = "intake" | "planned" | "running" | "waiting" | "reviewing" | "done" | "stopped";

/** 子 Agent 交回的六态结论。 */
export type ReportStatus = "completed" | "failed" | "blocked" | "needs_input" | "cancelled" | "timed_out";

/** 一次派活的状态。 */
export type AssignmentStatus = "dispatched" | "running" | "finished" | "failed";

/** 报告直通投递策略。 */
export type SubscriptionMode = "all" | "terminal" | "needs_input";

/** GET/PUT /api/v1/supervisor/settings */
export interface SupervisorSettings {
  accept_mode: AcceptMode;
  model_provider: string;
  model_name: string;
  max_tickets_per_thread: number;
  max_ticket_depth: number;
  max_concurrent_runs: number;
  updated_at: string | null;
}

/** 一次判断结论（只追加，不更新）。 */
export interface SupervisorEval {
  id: string;
  trigger_id: string;
  decision: SupervisorDecision;
  confidence: number | null;
  reason: string;
  risk: Record<string, unknown>;
  /** 模型调用元信息（provider / model / usage） */
  model: Record<string, unknown>;
  latency_ms: number | null;
  created_at: string;
}

/** 一条外部事件（消息 / webhook / 内部指令）。 */
export interface SupervisorTrigger {
  id: string;
  source_key: string;
  external_id: string;
  event_type: string;
  actor_id: string;
  actor_platform: string;
  thread_key: string;
  project_id: string | null;
  content: string;
  status: TriggerStatus;
  received_at: string | null;
  created_at: string;
  /** 最近一次判断（列表与详情都带） */
  eval: SupervisorEval | null;
  /** 全部判断历史（仅详情接口） */
  evals?: SupervisorEval[];
}

/** 一段持续对话（授权边界）。 */
export interface SupervisorThread {
  id: string;
  thread_key: string;
  source_key: string;
  project_id: string | null;
  title: string;
  summary: string | null;
  last_activity_at: string | null;
}

/** 一次派活记录：工单 → Agent / Task / DSH Run。 */
export interface SupervisorAssignment {
  id: string;
  ticket_id: string;
  agent_id: string | null;
  task_id: string | null;
  run_id: string | null;
  status: AssignmentStatus;
  started_at: string | null;
  finished_at: string | null;
}

/** 子 Agent 交回的结构化结论。 */
export interface SupervisorReport {
  id: string;
  ticket_id: string;
  assignment_id: string | null;
  status: ReportStatus;
  summary: string;
  payload: Record<string, unknown>;
  created_at: string;
}

/** 报告直通投递的订阅目标。 */
export interface SupervisorSubscription {
  id: string;
  ticket_id: string;
  source_key: string;
  external_id: string;
  mode: SubscriptionMode;
}

/** 一张可派活的工单。 */
export interface SupervisorTicket {
  id: string;
  thread_id: string;
  parent_ticket_id: string | null;
  project_id: string | null;
  task_id: string | null;
  plan_key: string;
  title: string;
  description: string;
  role: string;
  depends_on: string[];
  degraded: boolean;
  sequence: number;
  stage: TicketStage;
  created_at: string;
  updated_at: string;
  /** 最近一次派活（列表附带） */
  assignment: SupervisorAssignment | null;
  /** 最近一份报告（列表附带） */
  report: SupervisorReport | null;
  /** 以下仅详情接口返回 */
  assignments?: SupervisorAssignment[];
  reports?: SupervisorReport[];
  subscriptions?: SupervisorSubscription[];
}

/** 规划产出的工单树结构（未落库前的建议）。 */
export interface SupervisorPlan {
  degraded: boolean;
  reason: string;
  latency_ms: number | null;
  model_meta: Record<string, unknown>;
  tickets: Array<{
    key: string;
    title: string;
    role: string;
    depends_on: string[];
    sequence: number;
  }>;
}

/** 一次派发的结论。 */
export interface SupervisorDispatchOutcome {
  ticket_id: string;
  dispatched: boolean;
  reason: string;
  task_id: string | null;
  run_id: string;
  agent_id: string | null;
}

/** POST /api/v1/supervisor/observations/{id}/plan 的 data */
export interface SupervisorPlanResult {
  thread: SupervisorThread;
  plan: SupervisorPlan;
  tickets: SupervisorTicket[];
  dispatch: SupervisorDispatchOutcome[];
}

/** GET /api/v1/supervisor/overview 的 data */
export interface SupervisorOverview {
  settings: SupervisorSettings;
  counts: Partial<Record<TicketStage, number>>;
  tickets: SupervisorTicket[];
  pending_outbox: number;
}

/** 时间线条目：事件 / 工单 / 报告三合一。 */
export interface SupervisorTimelineItem {
  at: string;
  kind: "trigger" | "ticket" | "report";
  id: string;
  title: string;
  status: string;
  source_key?: string;
  actor_id?: string;
  thread_id?: string;
  summary?: string;
  ticket_id?: string;
}

/** GET /api/v1/supervisor/search 的一项。 */
export interface SupervisorSearchHit {
  kind: "ticket" | "report" | "digest";
  id: string;
  title: string;
  snippet: string;
  thread_id: string | null;
  project_id: string | null;
  status: string;
  at: string;
}

/** 线程收尾摘要。 */
export interface SupervisorDigest {
  id: string;
  thread_id: string | null;
  project_id: string | null;
  summary: string;
  decisions: unknown[];
  ticket_ids: string[];
  created_at: string;
}

/** GET /api/v1/supervisor/projects/{project_id} 的 data */
export interface SupervisorProjectOverview {
  project: Project;
  settings: SupervisorSettings;
  counts: Partial<Record<TicketStage, number>>;
  tickets: SupervisorTicket[];
  reports: SupervisorReport[];
  digests: SupervisorDigest[];
  timeline: SupervisorTimelineItem[];
}

/** POST /api/v1/supervisor/watchdog 的 data */
export interface SupervisorWatchdogResult {
  checked: number;
  expired: number;
  items: Array<{ ticket_id: string; expired: boolean; reason?: string }>;
}

/** POST /api/v1/supervisor/process 的 data */
export interface SupervisorProcessResult {
  processed: number;
  pending_outbox: number;
}

/** 判断层输出（人工重判接口返回）。 */
export interface SupervisorAssessment {
  decision: SupervisorDecision;
  reason: string;
  confidence: number | null;
  risk: Record<string, unknown>;
  should_dispatch: boolean;
  title: string;
  model_meta: Record<string, unknown>;
  latency_ms: number | null;
}

/** POST /api/v1/supervisor/observations/{id}/assess 的 data */
export interface SupervisorAssessResult {
  trigger: SupervisorTrigger;
  assessment: SupervisorAssessment | null;
}

/** POST /api/v1/supervisor/tickets/{id}/stop 的 data */
export interface SupervisorStopResult {
  ticket_id: string;
  stopped_run: string;
  report: ReportStatus;
}

/** POST /api/v1/supervisor/threads/{id}/dispatch 的 data */
export interface SupervisorDispatchThreadResult {
  dispatched: number;
  outcomes: SupervisorDispatchOutcome[];
}


/** 执行 Agent 的五个附加能力开关（R5；后端按 Agent 独立存储）。 */
export interface AgentCapability {
  agent: string;
  report_progress: boolean;
  pop_choices: boolean;
  builtin_browser: boolean;
  desktop_control: boolean;
  create_automations: boolean;
  desktop_control_available: boolean;
  desktop_control_reason: string;
}

/** 本机 Electron 桌面宿主的在线状态（R8）。 */
export interface DesktopHostStatus {
  online: boolean;
  host_id: string;
  last_seen_seconds: number | null;
  ttl_seconds: number;
  capabilities: string[];
  reason: string;
}

export type AgentCapabilityPatch = Partial<
  Pick<
    AgentCapability,
    | "report_progress"
    | "pop_choices"
    | "builtin_browser"
    | "desktop_control"
    | "create_automations"
  >
>;

/** 自动化定时规则（R6）。 */
export interface AutomationSchedule {
  kind: "daily" | "weekdays" | "weekly";
  time: string;
  weekday?: number | string;
}

export type AutomationTrigger = "scheduled" | "manual";
export type AutomationRunStatus = "running" | "succeeded" | "failed" | "cancelled" | "skipped";

export interface AutomationRun {
  id: string;
  automation_id: string;
  status: AutomationRunStatus;
  task_id: string | null;
  started_at: string | null;
  finished_at: string | null;
  reason: string | null;
  trigger: AutomationTrigger;
  created_at: string | null;
}

export interface Automation {
  id: string;
  name: string;
  agent: string;
  prompt: string;
  working_directory: string;
  trigger: AutomationTrigger;
  enabled: boolean;
  schedule: AutomationSchedule | null;
  timezone: string;
  permission_mode: PermissionMode;
  source: string;
  created_by_agent: string | null;
  next_run_at: string | null;
  last_run_at: string | null;
  deleted_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  latest_run: AutomationRun | null;
}

export interface AutomationInput {
  name: string;
  agent: string;
  prompt: string;
  working_directory: string;
  trigger: AutomationTrigger;
  enabled: boolean;
  schedule?: AutomationSchedule | null;
  timezone?: string;
  permission_mode: PermissionMode;
  source?: "user" | "agent";
  created_by_agent?: string | null;
}

/** 只读文件库条目（R7）。 */
export interface FileLibraryItem {
  id: string;
  file_name: string;
  path: string;
  mime: string;
  type: "pdf" | "office" | "image" | "audio" | "video";
  source: "user_upload" | "agent_generated";
  task_id: string | null;
  agent: string | null;
  last_seen_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  missing: boolean;
  missing_reason: string | null;
  task_title: string | null;
}

/** 创作列表项（GET /artifacts 的 page/doc/design 投影）。 */
export interface ArtifactItem {
  id: string;
  type: string;
  title: string;
  description: string;
  icon: string;
  label: string;
  pinned: boolean;
  version: number;
  updated_at: string;
  summary?: string;
}
