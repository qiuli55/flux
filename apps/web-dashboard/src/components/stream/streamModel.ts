/**
 * Codex 式流式输出的纯状态归约层。
 *
 * 一条助手工作流被摊成按时间排列的阶段：思考 / 正文 / 单个命令或工具。
 * 思考与正文的增量先进缓冲，由 flush（默认 ~16ms 一帧）一次性合并进快照，
 * 避免 SSE 几十毫秒一条时整页重渲染。工具事件按 call_id 原地合并，
 * stdout 增量在同一个 step 上累加，Run 收尾时统一收起。
 *
 * 本模块不依赖 React / DOM，可直接单测。
 */
import type { TaskStreamEvent } from "../../api/taskEvents";

export type StreamToolStatus = "running" | "done" | "failed" | "stopped";

export interface StreamToolStep {
  /** call_id；没有时用内部生成的 id 兜底 */
  id: string;
  name: string;
  detail: string;
  output: string;
  status: StreamToolStatus;
  category: string;
  paths: string[];
}

export interface StreamThoughtStage {
  type: "thought";
  id: string;
  text: string;
  active: boolean;
  startedAt: number;
  endedAt: number | null;
}

export interface StreamTextStage {
  type: "text";
  id: string;
  text: string;
  phase: string;
}

export interface StreamToolStage {
  type: "tool";
  id: string;
  step: StreamToolStep;
  startedAt: number;
  endedAt: number | null;
}

export type StreamStage = StreamThoughtStage | StreamTextStage | StreamToolStage;

export interface StreamErrorLine {
  id: string;
  text: string;
}

export interface StreamSnapshot {
  stages: StreamStage[];
  errors: StreamErrorLine[];
  /** 本轮是否仍在进行（决定底部 Working 状态行） */
  live: boolean;
  startedAt: number;
  endedAt: number | null;
  error: string | null;
  stopped: boolean;
  runId: string;
  /** 本轮最终答复落库后的消息 id：时间线据此挂到那条消息上方 */
  resultMessageId: string;
}

/** 单段正文上限：异常长的回复只保留尾部，快照不无限膨胀。 */
const TEXT_LIMIT = 24_000;
/** 单段思考上限。 */
const THOUGHT_LIMIT = 4_000;
/** 阶段总数上限：超出时丢最早的，保留最后一段。 */
const STAGE_LIMIT = 80;

const TERMINAL_RUN_STATUSES = new Set([
  "completed",
  "complete",
  "done",
  "success",
  "succeeded",
  "failed",
  "failure",
  "error",
  "errored",
  "timeout",
  "timed_out",
  "cancelled",
  "canceled",
  "stopped",
  "interrupted",
]);

const FAILED_RUN_STATUSES = new Set(["failed", "failure", "error", "errored", "timeout", "timed_out"]);
const STOPPED_RUN_STATUSES = new Set(["cancelled", "canceled", "stopped", "interrupted"]);

/** 落库后代表「本轮文字回复已结束」的消息类型；审批 / 计划等中间消息不在内。 */
const PERSISTED_REPLY_KINDS = new Set(["text", "final", "summary", "run_finished"]);

function emptySnapshot(): StreamSnapshot {
  return {
    stages: [],
    errors: [],
    live: false,
    startedAt: 0,
    endedAt: null,
    error: null,
    stopped: false,
    runId: "",
    resultMessageId: "",
  };
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function stringList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

function normalizeToolStatus(raw: string): StreamToolStatus {
  const value = raw.trim().toLowerCase();
  if (["completed", "complete", "done", "success", "succeeded"].includes(value)) return "done";
  if (["failed", "failure", "error", "errored", "timeout", "timed_out"].includes(value)) return "failed";
  if (["cancelled", "canceled", "stopped", "interrupted"].includes(value)) return "stopped";
  return "running";
}

function closeThoughts(stages: StreamStage[], now: number): StreamStage[] {
  return stages.map((stage) =>
    stage.type === "thought" && stage.active
      ? { ...stage, active: false, endedAt: stage.endedAt ?? now }
      : stage,
  );
}

function closeAll(stages: StreamStage[], now: number, status: StreamToolStatus): StreamStage[] {
  return stages.map((stage) => {
    if (stage.type === "thought") {
      return stage.active ? { ...stage, active: false, endedAt: stage.endedAt ?? now } : stage;
    }
    if (stage.type === "tool") {
      const step =
        stage.step.status === "running" ? { ...stage.step, status } : stage.step;
      const ended = stage.endedAt ?? (step.status === "running" ? null : now);
      return { ...stage, step, endedAt: ended };
    }
    return stage;
  });
}

function capStages(stages: StreamStage[]): StreamStage[] {
  return stages.length <= STAGE_LIMIT ? stages : stages.slice(-STAGE_LIMIT);
}

function mergeOutput(previous: string, incoming: string, running: boolean): string {
  if (!incoming) return previous;
  if (!previous) return incoming;
  if (incoming === previous) return previous;
  if (incoming.startsWith(previous)) return incoming;
  if (previous.startsWith(incoming)) return previous;
  if (running) return previous + incoming;
  return incoming;
}

function replaceAt<T>(items: T[], index: number, value: T): T[] {
  const next = items.slice();
  next[index] = value;
  return next;
}

export class TaskStreamStore {
  private snapshot: StreamSnapshot = emptySnapshot();
  private pendingText = "";
  private pendingThought = "";
  private pendingPhase = "";
  private lastSeq = 0;
  private nextId = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private runActive = false;
  private readonly listeners = new Set<() => void>();
  private readonly now: () => number;

  constructor(now: () => number = Date.now) {
    this.now = now;
  }

  getSnapshot = (): StreamSnapshot => this.snapshot;

  /** 已应用的最大 seq：断线重连时作为 after_seq，避免重放整段缓冲。 */
  get lastEventSeq(): number {
    return this.lastSeq;
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  apply(event: TaskStreamEvent): void {
    const seq = Number(event.seq) || 0;
    if (seq > 0) {
      if (seq <= this.lastSeq) return;
      this.lastSeq = seq;
    }
    const data = event.data ?? {};
    switch (event.type) {
      case "assistant_start":
        this.onAssistantStart();
        break;
      case "assistant_delta":
        this.onAssistantDelta(text(data.text));
        break;
      case "assistant_message":
        this.onAssistantMessage(data);
        break;
      case "assistant_error":
        this.onAssistantError(text(data.error) || text(data.text) || "回复中断");
        break;
      case "run_started":
        this.onRunStarted(text(data.run_id));
        break;
      case "run_event":
        this.onRunEvent(data);
        break;
      case "run_status":
      case "run_finished":
        this.onRunSettled(data);
        break;
      case "user_message":
        this.resetActivity();
        break;
      default:
        break;
    }
  }

  /** 把缓冲的思考 / 正文合并进快照；没有缓冲时原样返回（不产生新快照）。 */
  flush(): void {
    this.flushInternal();
  }

  /** 用户点停止 / 按 Esc：保留已生成内容，运行中的步骤标成已停止。 */
  markStopped(): void {
    this.flushInternal();
    this.runActive = false;
    this.commit({
      ...this.snapshot,
      stages: closeAll(this.snapshot.stages, this.now(), "stopped"),
      live: false,
      stopped: true,
      endedAt: this.snapshot.endedAt ?? this.now(),
    });
  }

  /** 切换任务：清空过程并把去重水位归零（新任务的 seq 从 1 开始）。 */
  resetTask(): void {
    this.lastSeq = 0;
    this.resetActivity();
  }

  /**
   * 任务已到终态（刷新兜底）：收起进行中的步骤，但不标成「用户停止」。
   * `run_status` / `run_finished` 可能晚于轮询到达，这里只做幂等收尾。
   */
  settle(status: "completed" | "failed" | "cancelled" = "completed"): void {
    this.flushInternal();
    this.runActive = false;
    const toolStatus: StreamToolStatus = status === "failed" ? "failed" : status === "cancelled" ? "stopped" : "done";
    this.commit({
      ...this.snapshot,
      stages: closeAll(this.snapshot.stages, this.now(), toolStatus),
      live: false,
      endedAt: this.snapshot.endedAt ?? this.now(),
      stopped: this.snapshot.stopped || status === "cancelled",
      error: status === "failed" ? this.snapshot.error ?? "执行失败" : this.snapshot.error,
    });
  }

  /** 新一轮（用户发消息）：清空上一轮过程，保留去重水位。 */
  resetActivity(): void {
    this.cancelTimer();
    this.pendingText = "";
    this.pendingThought = "";
    this.pendingPhase = "";
    this.runActive = false;
    this.commit(emptySnapshot());
  }

  // ------------------------------------------------------------ 事件

  private onAssistantStart(): void {
    this.flushInternal();
    this.commit({
      ...this.snapshot,
      stages: closeThoughts(this.snapshot.stages, this.now()),
      live: true,
      startedAt: this.snapshot.startedAt || this.now(),
      endedAt: null,
      error: null,
      stopped: false,
    });
  }

  private onAssistantDelta(chunk: string): void {
    this.ensureLive();
    if (!chunk) return;
    this.bufferText(chunk, "");
  }

  private onAssistantMessage(data: Record<string, unknown>): void {
    const message = data.message;
    if (typeof message !== "object" || message === null) return;
    const kind = text((message as Record<string, unknown>).kind);
    const messageId = text((message as Record<string, unknown>).id);
    if (!PERSISTED_REPLY_KINDS.has(kind)) return;
    this.flushInternal();
    // 正文不在这里删：是否已被落库消息覆盖由渲染层按 resultMessageId 判断，
    // 这样消息列表还没刷新时也不会出现「文字先消失」。
    if (this.runActive) {
      if (!messageId) return;
      this.commit({ ...this.snapshot, resultMessageId: messageId });
      return;
    }
    this.commit({
      ...this.snapshot,
      stages: closeAll(this.snapshot.stages, this.now(), "done"),
      live: false,
      endedAt: this.snapshot.endedAt ?? this.now(),
      resultMessageId: messageId || this.snapshot.resultMessageId,
    });
  }

  private onAssistantError(message: string): void {
    this.flushInternal();
    this.commit({
      ...this.snapshot,
      stages: closeAll(this.snapshot.stages, this.now(), "failed"),
      live: false,
      error: message,
      endedAt: this.snapshot.endedAt ?? this.now(),
    });
  }

  private onRunStarted(runId: string): void {
    this.runActive = true;
    this.flushInternal();
    const sameRun = Boolean(runId) && runId === this.snapshot.runId;
    if (sameRun && this.snapshot.live) {
      // 同一 Run 的迟到 run_started（增量先到、启动事件后到）：保留已有阶段与计时
      return;
    }
    this.commit({
      ...this.snapshot,
      stages: closeThoughts(this.snapshot.stages, this.now()),
      runId: runId || this.snapshot.runId,
      live: true,
      startedAt: this.snapshot.startedAt || this.now(),
      endedAt: null,
      error: null,
      stopped: false,
      resultMessageId: sameRun ? this.snapshot.resultMessageId : "",
    });
  }

  private onRunEvent(data: Record<string, unknown>): void {
    const kind = text(data.kind);
    this.runActive = true;
    if (kind === "thinking") {
      const chunk = text(data.text);
      if (!chunk) {
        this.flushInternal();
        this.openThought();
        this.ensureLive();
        return;
      }
      this.ensureLive();
      this.bufferThought(chunk);
      return;
    }
    if (kind === "text") {
      const chunk = text(data.text);
      this.ensureLive();
      if (chunk) this.bufferText(chunk, text(data.phase));
      return;
    }
    if (kind === "tool") {
      this.flushInternal();
      this.applyTool(data);
      this.ensureLive();
      return;
    }
    if (kind === "error") {
      this.flushInternal();
      this.pushError(text(data.text) || "执行出错");
    }
  }

  private onRunSettled(data: Record<string, unknown>): void {
    const raw = text(data.status).trim().toLowerCase();
    if (!raw || !TERMINAL_RUN_STATUSES.has(raw)) return;
    this.flushInternal();
    const message =
      typeof data.message === "object" && data.message !== null
        ? (data.message as Record<string, unknown>)
        : null;
    const messageId = message ? text(message.id) : "";
    // 同一轮收尾会从两条路径到达（run_status 先到、run_finished 带结果消息后到，
    // 任务轮询也可能再补一次）：已经收过时只补结果消息 id，不重复提交整份快照。
    if (!this.snapshot.live && this.snapshot.endedAt !== null) {
      if (messageId && messageId !== this.snapshot.resultMessageId) {
        this.commit({ ...this.snapshot, resultMessageId: messageId });
      }
      return;
    }
    const stages = this.snapshot.stages;
    const failed = FAILED_RUN_STATUSES.has(raw);
    const stopped = STOPPED_RUN_STATUSES.has(raw);
    const toolStatus: StreamToolStatus = failed ? "failed" : stopped ? "stopped" : "done";
    this.runActive = false;
    this.commit({
      ...this.snapshot,
      stages: closeAll(stages, this.now(), toolStatus),
      live: false,
      endedAt: this.snapshot.endedAt ?? this.now(),
      error: failed ? text(data.error) || this.snapshot.error || "执行失败" : this.snapshot.error,
      stopped: this.snapshot.stopped || stopped,
      resultMessageId: messageId || this.snapshot.resultMessageId,
    });
  }

  // ------------------------------------------------------------ 阶段维护

  private ensureLive(): void {
    if (this.snapshot.live) return;
    this.commit({
      ...this.snapshot,
      live: true,
      startedAt: this.snapshot.startedAt || this.now(),
      endedAt: null,
      error: null,
      stopped: false,
    });
  }

  private openThought(): void {
    const now = this.now();
    const stages = this.snapshot.stages;
    const last = stages[stages.length - 1];
    if (last && last.type === "thought") {
      this.commit({
        ...this.snapshot,
        stages: replaceAt(stages, stages.length - 1, { ...last, active: true, endedAt: null }),
      });
      return;
    }
    const stage: StreamThoughtStage = {
      type: "thought",
      id: this.newId("think"),
      text: "",
      active: true,
      startedAt: now,
      endedAt: null,
    };
    this.commit({ ...this.snapshot, stages: capStages([...closeThoughts(stages, now), stage]) });
  }

  private applyTool(data: Record<string, unknown>): void {
    const now = this.now();
    const callId = text(data.call_id);
    const name = text(data.name);
    const detail = text(data.detail);
    const output = text(data.output);
    const statusRaw = text(data.status);
    const status = normalizeToolStatus(statusRaw);
    const category = text(data.category);
    const paths = stringList(data.paths);
    const stages = this.snapshot.stages;

    let index = -1;
    if (callId) index = stages.findIndex((stage) => stage.type === "tool" && stage.step.id === callId);
    if (index < 0 && !callId && status !== "running") {
      for (let i = stages.length - 1; i >= 0; i -= 1) {
        const stage = stages[i];
        if (!stage || stage.type !== "tool" || stage.step.status !== "running") continue;
        if (name && stage.step.name !== name && stage.step.name !== "tool") continue;
        index = i;
        break;
      }
    }

    if (index >= 0) {
      const stage = stages[index];
      if (!stage || stage.type !== "tool") return;
      const previous = stage.step;
      const nextStatus = statusRaw ? status : previous.status;
      const step: StreamToolStep = {
        ...previous,
        name: name && name !== "tool" ? name : previous.name,
        detail: detail || previous.detail,
        output: mergeOutput(previous.output, output, nextStatus === "running"),
        status: nextStatus,
        category: category || previous.category,
        paths: paths.length > 0 ? paths : previous.paths,
      };
      const next: StreamToolStage = {
        ...stage,
        step,
        endedAt: nextStatus === "running" ? null : stage.endedAt ?? now,
      };
      this.commit({ ...this.snapshot, stages: replaceAt(stages, index, next) });
      return;
    }

    const step: StreamToolStep = {
      id: callId || this.newId("tool"),
      name: name || "tool",
      detail,
      output,
      status,
      category,
      paths,
    };
    const stage: StreamToolStage = {
      type: "tool",
      id: step.id,
      step,
      startedAt: now,
      endedAt: status === "running" ? null : now,
    };
    this.commit({
      ...this.snapshot,
      stages: capStages([...closeThoughts(stages, now), stage]),
    });
  }

  private pushError(message: string): void {
    const line: StreamErrorLine = { id: this.newId("err"), text: message };
    this.commit({
      ...this.snapshot,
      errors: [...this.snapshot.errors, line].slice(-6),
      live: true,
      startedAt: this.snapshot.startedAt || this.now(),
    });
  }

  // ------------------------------------------------------------ 缓冲

  private bufferText(chunk: string, phase: string): void {
    if (this.pendingThought) this.flushThoughtOnly();
    if (this.pendingText && this.pendingPhase !== phase) this.flushTextOnly();
    this.pendingPhase = phase;
    this.pendingText += chunk;
    this.scheduleFlush();
  }

  private bufferThought(chunk: string): void {
    if (this.pendingText) this.flushTextOnly();
    this.pendingThought += chunk;
    this.scheduleFlush();
  }

  private flushInternal(): void {
    this.cancelTimer();
    if (!this.pendingText && !this.pendingThought) return;
    const now = this.now();
    let stages = this.snapshot.stages;
    if (this.pendingThought) {
      stages = this.appendThought(stages, this.pendingThought, now);
      this.pendingThought = "";
    }
    if (this.pendingText) {
      stages = this.appendText(stages, this.pendingText, this.pendingPhase, now);
      this.pendingText = "";
    }
    this.commit({
      ...this.snapshot,
      stages: capStages(stages),
      startedAt: this.snapshot.startedAt || now,
    });
  }

  private flushTextOnly(): void {
    if (!this.pendingText) return;
    const now = this.now();
    const stages = this.appendText(this.snapshot.stages, this.pendingText, this.pendingPhase, now);
    this.pendingText = "";
    this.commit({
      ...this.snapshot,
      stages: capStages(stages),
      startedAt: this.snapshot.startedAt || now,
    });
  }

  private flushThoughtOnly(): void {
    if (!this.pendingThought) return;
    const now = this.now();
    const stages = this.appendThought(this.snapshot.stages, this.pendingThought, now);
    this.pendingThought = "";
    this.commit({
      ...this.snapshot,
      stages: capStages(stages),
      startedAt: this.snapshot.startedAt || now,
    });
  }

  private appendThought(stages: StreamStage[], chunk: string, now: number): StreamStage[] {
    const last = stages[stages.length - 1];
    if (last && last.type === "thought") {
      return replaceAt(stages, stages.length - 1, {
        ...last,
        text: (last.text + chunk).slice(-THOUGHT_LIMIT),
        active: true,
        endedAt: null,
      });
    }
    const stage: StreamThoughtStage = {
      type: "thought",
      id: this.newId("think"),
      text: chunk.slice(-THOUGHT_LIMIT),
      active: true,
      startedAt: now,
      endedAt: null,
    };
    return [...closeThoughts(stages, now), stage];
  }

  private appendText(stages: StreamStage[], chunk: string, phase: string, now: number): StreamStage[] {
    const last = stages[stages.length - 1];
    if (last && last.type === "text" && last.phase === phase) {
      return replaceAt(stages, stages.length - 1, {
        ...last,
        text: (last.text + chunk).slice(-TEXT_LIMIT),
      });
    }
    const stage: StreamTextStage = {
      type: "text",
      id: this.newId("text"),
      text: chunk.slice(-TEXT_LIMIT),
      phase,
    };
    return [...closeThoughts(stages, now), stage];
  }

  // ------------------------------------------------------------ 基础设施

  private scheduleFlush(): void {
    if (this.timer !== null) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      this.flushInternal();
    }, 16);
  }

  private cancelTimer(): void {
    if (this.timer === null) return;
    clearTimeout(this.timer);
    this.timer = null;
  }

  private commit(next: StreamSnapshot): void {
    this.snapshot = next;
    for (const listener of this.listeners) listener();
  }

  private newId(prefix: string): string {
    this.nextId += 1;
    return `${prefix}-${this.nextId}`;
  }
}

/** 与落库正文比对时，短文本只认完全相等，避免「好的」这类短句被误删。 */
const PERSIST_MATCH_MIN = 160;

/**
 * 最终答复已经落库成消息时，把时间线尾部重复的那段正文摘掉。
 *
 * 落库正文是完整内容，流式单段正文有长度上限、长回答可能只剩尾部，
 * 所以「相等 / 互为前后缀且足够长」都视为同一段话。
 */
export function dedupeStreamText(snapshot: StreamSnapshot, persisted: string): StreamSnapshot {
  const target = persisted.trim();
  if (!target) return snapshot;
  for (let index = snapshot.stages.length - 1; index >= 0; index -= 1) {
    const stage = snapshot.stages[index];
    if (!stage || stage.type !== "text") continue;
    const live = stage.text.trim();
    if (!live) return snapshot;
    const same =
      live === target ||
      (target.endsWith(live) && live.length >= PERSIST_MATCH_MIN) ||
      (target.startsWith(live) && live.length >= PERSIST_MATCH_MIN);
    if (!same) return snapshot;
    return {
      ...snapshot,
      stages: [...snapshot.stages.slice(0, index), ...snapshot.stages.slice(index + 1)],
    };
  }
  return snapshot;
}

/**
 * 任务仍在执行但这一轮还没有任何增量（刷新页面 / 刚打开任务）时，
 * 补一个只有状态行的快照：用户至少能看到 Working… 与停止入口。
 * 已经开始计时或已有过程行时原样返回。
 */
export function ensureRunningSnapshot(snapshot: StreamSnapshot, running: boolean): StreamSnapshot {
  if (!running || snapshot.live || snapshot.stages.length > 0) return snapshot;
  // 还没有任何增量，拿不到真实起点：状态行只显示 Working…，不显示时长（避免每次渲染都变）。
  return { ...snapshot, live: true, startedAt: 0, endedAt: null };
}

/** 步骤用时：不足 1 秒也显示 0.x s，流式头几帧不会出现奇怪的空值。 */
export function formatStepDuration(elapsedMs: number): string {
  const seconds = Math.max(0, elapsedMs) / 1000;
  return `${seconds.toFixed(1)}s`;
}

/** 整轮用时：12s / 1m 05s / 1h 02m。 */
export function formatElapsed(elapsedMs: number): string {
  const total = Math.floor(Math.max(0, elapsedMs) / 1000);
  if (total < 60) return `${total}s`;
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  if (minutes < 60) return `${minutes}m ${String(seconds).padStart(2, "0")}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${String(minutes % 60).padStart(2, "0")}m`;
}
