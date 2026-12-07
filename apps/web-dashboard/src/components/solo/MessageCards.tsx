import { useRef, useState, type ReactNode } from "react";
import { api } from "../../api/client";
import type { Change, TaskMessage } from "../../api/types";
import { isReviewableChange } from "../../app/proposalReview";
import { Icon } from "../../shell/Icon";
import {
  ConfirmationWidget,
  GenerativeWidgetBody,
  InteractiveHtmlSandbox,
  PlanWidget,
  RichMarkdownView,
  type BarChartItem,
  type GenerativeWidgetSpec,
  type KvItem,
  type MetricItem,
  type PlanStepItem,
} from "../generative/GenerativeWidgets";
import { ProposalVerification } from "../ide/ProposalVerification";
import "./message-cards.css";

type Tone = "plain" | "attention" | "failed" | "passed";

export function MessageCard({ title, icon, tone = "plain", status, children, actions }: {
  title: string;
  icon: string;
  tone?: Tone;
  status?: string;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <section className="flux-message-card" data-tone={tone} aria-label={title}>
      <header className="flux-message-card-head">
        <span className="flux-message-card-icon"><Icon name={icon} aria-hidden="true" /></span>
        <strong>{title}</strong>
        {status ? <span className="flux-message-card-state">{status}</span> : null}
      </header>
      {children && <div className="flux-message-card-body">{children}</div>}
      {actions && <div className="flux-message-card-actions">{actions}</div>}
    </section>
  );
}

const decisionStates = new Map([
  ["resolved", "已决定"],
  ["auto_resolved", "按推荐执行"],
  ["rejected", "已退回"],
  ["expired", "已超时"],
]);
const resourceId = /^(?:[\da-f]{32}|[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12})$/i;
const text = (value: unknown) => typeof value === "string" ? value.trim() : "";
const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

export type MessagePresentation =
  | { type: "run"; status: "completed" | "failed" | "cancelled"; runId: string }
  | { type: "decision"; question: string; state: string; outcome: string }
  | { type: "handoff"; from: string; to: string; revision: string }
  | { type: "design"; title: string; description: string; screens: number | null }
  | {
      type: "artifact";
      id: string;
      title: string;
      summary: string;
      artifactType: "page" | "doc";
      media: string;
      version: string;
    }
  | { type: "delivery"; id: string; note: string; files: { index: number; name: string; size: string }[] }
  | { type: "plan"; title: string; steps: PlanStepItem[]; files: string[] }
  | { type: "confirmation"; title: string; items: KvItem[] }
  | { type: "widget"; spec: GenerativeWidgetSpec };

function parseWidgetSpec(p: Record<string, unknown>): GenerativeWidgetSpec | null {
  const widgetType = text(p.widget_type) || text(p.widgetType) || text(p.component);
  const title = text(p.title) || "生成式组件";
  if (widgetType === "metrics" && Array.isArray(p.items)) {
    const items: MetricItem[] = [];
    for (const raw of p.items) {
      if (!isObject(raw)) continue;
      const label = text(raw.label);
      const value = text(raw.value) || (typeof raw.value === "number" ? String(raw.value) : "");
      if (!label || !value) continue;
      const trend = raw.trend === "up" || raw.trend === "down" ? raw.trend : "flat";
      items.push({ label, value, delta: text(raw.delta) || undefined, trend });
    }
    return items.length ? { widgetType: "metrics", title, items } : null;
  }
  if (widgetType === "bar_chart" && Array.isArray(p.items)) {
    const items: BarChartItem[] = [];
    for (const raw of p.items) {
      if (!isObject(raw)) continue;
      const label = text(raw.label);
      const value = typeof raw.value === "number" && Number.isFinite(raw.value) ? raw.value : null;
      if (!label || value === null) continue;
      items.push({ label, value, unit: text(raw.unit) || undefined });
    }
    return items.length ? { widgetType: "bar_chart", title, items } : null;
  }
  if (widgetType === "table" && Array.isArray(p.columns) && Array.isArray(p.rows)) {
    const columns = p.columns.map((c) => text(c)).filter(Boolean);
    const rows = p.rows
      .filter((r): r is unknown[] => Array.isArray(r))
      .map((r) => r.map((cell) => (cell === null || cell === undefined ? "" : String(cell))));
    return columns.length ? { widgetType: "table", title, columns, rows } : null;
  }
  if (widgetType === "checklist" && Array.isArray(p.steps)) {
    const steps: PlanStepItem[] = [];
    for (const raw of p.steps) {
      if (typeof raw === "string" && raw.trim()) steps.push({ text: raw.trim() });
      else if (isObject(raw) && text(raw.text || raw.title)) {
        steps.push({ text: text(raw.text) || text(raw.title), done: Boolean(raw.done) });
      }
    }
    const files = Array.isArray(p.files) ? p.files.map((f) => text(f)).filter(Boolean) : [];
    return steps.length ? { widgetType: "checklist", title, steps, files } : null;
  }
  if (widgetType === "kv_grid" && Array.isArray(p.items)) {
    const items: KvItem[] = [];
    for (const raw of p.items) {
      if (!isObject(raw)) continue;
      const label = text(raw.label) || text(raw.key);
      const value = text(raw.value);
      if (label && value) items.push({ label, value });
    }
    return items.length ? { widgetType: "kv_grid", title, items } : null;
  }
  if (widgetType === "html" && text(p.html)) {
    return { widgetType: "html", title, html: text(p.html) };
  }
  return null;
}

export function presentMessage(message: TaskMessage, taskId: string): MessagePresentation | null {
  if (message.task_id !== taskId || !isObject(message.payload)) return null;
  const p = message.payload;
  if (message.kind === "decision_result" && isObject(p.decision)) {
    const question = text(p.decision.question);
    const status = text(p.decision.status);
    const state = decisionStates.get(status);
    return state && question ? { type: "decision", question, state, outcome: text(p.decision.chosen) } : null;
  }
  if (message.role !== "assistant") return null;
  switch (message.kind) {
    case "run_finished":
      return p.status === "completed" || p.status === "failed" || p.status === "cancelled"
        ? { type: "run", status: p.status, runId: text(p.run_id) } : null;
    case "handoff": {
      const revision = text(p.source_revision);
      return p.schema_version === 2 && /^[\da-f]{64}$/i.test(revision)
        ? { type: "handoff", from: text(p.from_agent), to: text(p.to_agent), revision } : null;
    }
    case "design_card": {
      const id = text(p.design_id);
      const title = text(p.name) || text(p.title);
      if (!id || !title) return null;
      const screens = typeof p.screen_count === "number" && Number.isSafeInteger(p.screen_count) && p.screen_count >= 0
        ? p.screen_count : null;
      return { type: "design", title, description: text(p.description), screens };
    }
    case "artifact_card": {
      const id = text(p.artifact_id);
      const title = text(p.title);
      const artifactType = p.type === "page" ? "page" : "doc";
      return resourceId.test(id) && title
        ? {
            type: "artifact",
            id,
            title,
            summary: text(p.summary) || text(p.description),
            artifactType,
            media: artifactType === "page" ? "交互页面" : "文档",
            version:
              typeof p.version === "number" && Number.isSafeInteger(p.version) && p.version > 0
                ? `v${p.version}`
                : "",
          }
        : null;
    }
    case "plan": {
      const title = text(p.title) || "实施计划";
      const rawSteps = Array.isArray(p.steps) ? p.steps : [];
      const steps: PlanStepItem[] = [];
      for (const raw of rawSteps) {
        if (typeof raw === "string" && raw.trim()) steps.push({ text: raw.trim() });
        else if (isObject(raw) && (text(raw.text) || text(raw.title))) {
          steps.push({ text: text(raw.text) || text(raw.title), done: Boolean(raw.done) });
        }
      }
      const files = Array.isArray(p.files) ? p.files.map((f) => text(f)).filter(Boolean) : [];
      return steps.length ? { type: "plan", title, steps, files } : null;
    }
    case "confirmation": {
      const rawItems = Array.isArray(p.items) ? p.items : [];
      const items: KvItem[] = [];
      for (const raw of rawItems) {
        if (!isObject(raw)) continue;
        const label = text(raw.label) || text(raw.key);
        const value = text(raw.value);
        if (label && value) items.push({ label, value });
      }
      return items.length ? { type: "confirmation", title: text(p.title) || "执行规格确认", items } : null;
    }
    case "widget_card":
    case "generative_card": {
      const spec = parseWidgetSpec(p);
      return spec ? { type: "widget", spec } : null;
    }
    case "file_card": {
      const id = text(p.delivery_id);
      if (!resourceId.test(id) || !Array.isArray(p.files)) return null;
      const seen = new Set<number>();
      const files: { index: number; name: string; size: string }[] = [];
      for (const item of p.files.slice(0, 9)) {
        if (!isObject(item) || typeof item.index !== "number" || !Number.isInteger(item.index) ||
            item.index < 0 || item.index >= 9 || seen.has(item.index) || !text(item.name)) continue;
        seen.add(item.index);
        files.push({ index: item.index, name: text(item.name), size: text(item.size_label) });
      }
      return files.length ? { type: "delivery", id, note: text(p.note), files } : null;
    }
    default:
      return null;
  }
}

function ArtifactPreview({ card }: { card: Extract<MessagePresentation, { type: "artifact" }> }) {
  const [content, setContent] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  async function open() {
    if (pending.current) return;
    if (content !== null) { setContent(null); return; }
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      const detail = await api.getArtifactContent(card.id);
      setContent(typeof detail.content === "string" ? detail.content : "");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "无法打开创作成品");
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  const isPage = card.artifactType === "page";
  return (
    <MessageCard
      title={card.title}
      icon="layers"
      tone={isPage ? "attention" : "plain"}
      status={[card.media, isPage ? "可运行" : "", card.version].filter(Boolean).join(" · ")}
      actions={
        <button
          type="button"
          className="btn btn-ghost btn-xs"
          onClick={() => void open()}
          disabled={busy}
          aria-expanded={content !== null}
        >
          {busy ? "正在读取…" : content === null ? (isPage ? "运行交互页面" : "查看内容") : "收起内容"}
        </button>
      }
    >
      {card.summary && <p>{card.summary}</p>}
      {error && (
        <p className="flux-message-card-error" role="alert">
          {error}
        </p>
      )}
      {content !== null &&
        (isPage ? (
          <InteractiveHtmlSandbox title={card.title} html={content} height={380} />
        ) : (
          <RichMarkdownView content={content} />
        ))}
    </MessageCard>
  );
}

function DeliveryCard({ card }: { card: Extract<MessagePresentation, { type: "delivery" }> }) {
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState("");
  const pending = useRef(false);
  async function download(file: (typeof card.files)[number]) {
    if (pending.current) return;
    pending.current = true;
    setBusy(file.index);
    setError("");
    try {
      await api.downloadDeliveredFile(card.id, file.index, file.name);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "文件下载失败");
    } finally {
      pending.current = false;
      setBusy(null);
    }
  }
  return (
    <MessageCard title="交付文件" icon="files" status={`${card.files.length} 个文件`}>
      {card.note && <p>{card.note}</p>}
      <ul className="flux-message-file-list">
        {card.files.map(file => (
          <li key={file.index}>
            <span><b>{file.name}</b>{file.size && <small>{file.size}</small>}</span>
            <button type="button" className="btn btn-ghost btn-xs" aria-label={`下载 ${file.name}`}
              disabled={busy !== null} onClick={() => void download(file)}>
              {busy === file.index ? "正在下载…" : "下载"}
            </button>
          </li>
        ))}
      </ul>
      {error && <p className="flux-message-card-error" role="alert">{error}</p>}
    </MessageCard>
  );
}

export function StructuredMessageCard({ card, content }: { card: MessagePresentation; content: string }) {
  switch (card.type) {
    case "design":
      return (
        <MessageCard
          title={card.title}
          icon="layers"
          status={card.screens === null ? "设计稿 / 画布" : `设计稿 / 画布 · ${card.screens} 屏`}
        >
          {card.description && <p>{card.description}</p>}
        </MessageCard>
      );
    case "artifact":
      return <ArtifactPreview key={card.id} card={card} />;
    case "plan":
      return (
        <MessageCard title={card.title} icon="check" status={`计划 · ${card.steps.length} 步`}>
          <PlanWidget steps={card.steps} files={card.files} />
        </MessageCard>
      );
    case "confirmation":
      return (
        <MessageCard title={card.title} icon="shield" tone="attention" status="规格确认">
          <ConfirmationWidget items={card.items} />
        </MessageCard>
      );
    case "widget":
      return (
        <MessageCard title={card.spec.title} icon="layers" tone="attention" status="生成式组件">
          <GenerativeWidgetBody spec={card.spec} />
        </MessageCard>
      );
    case "delivery":
      return <DeliveryCard key={card.id} card={card} />;
    case "decision":
      return <MessageCard title={card.question} icon="shield" status={card.state}>
        {(card.outcome || content) && <p>{card.outcome || content}</p>}
      </MessageCard>;
    case "handoff":
      return <MessageCard title="Agent 交接" icon="branch" status={card.revision.slice(0, 8)}>
        {(card.from || card.to) && <p>{card.from || "原 Agent"} → {card.to || "接手 Agent"}</p>}
        {content && <details><summary>查看交接依据</summary><pre>{content}</pre></details>}
      </MessageCard>;
    case "run": {
      const stopped = card.status !== "completed";
      const title = card.status === "failed" ? "执行失败" : card.status === "cancelled" ? "执行已取消" : "执行已结束";
      return <>
        <MessageCard title={title} icon={stopped ? "activity" : "check"}
          tone={card.status === "failed" ? "failed" : "plain"}
          status={card.runId ? card.runId.slice(0, 8) : undefined}>
          {stopped && content && <details><summary>查看执行结果</summary><pre>{content}</pre></details>}
        </MessageCard>
        {!stopped && content && <div className="msg-text">{content}</div>}
      </>;
    }
  }
}

type ChangeBatch = [Change, ...Change[]];

function groupVerificationBatches(changes: Change[]): ChangeBatch[] {
  const groups = new Map<string, ChangeBatch>();
  for (const change of [...changes].reverse()) {
    const result = change.verification;
    const key = result?.batch_id && result.rollback !== "incomplete"
      ? `batch:${result.batch_id}:${result.status}:${result.rollback ?? ""}:${change.status}`
      : `proposal:${change.id}`;
    const group = groups.get(key);
    if (group) group.push(change);
    else groups.set(key, [change]);
  }
  return [...groups.values()];
}

export function ChangeMessageCards({ taskId, changes, latestIds, canContinue, busy, onReview, onRepair }: {
  taskId: string;
  changes: Change[];
  latestIds: ReadonlySet<string>;
  canContinue: boolean;
  busy: boolean;
  onReview: (change: Change) => void;
  onRepair: (change: Change) => void;
}) {
  const visible = changes.filter(change => change.task_id === taskId);
  if (!visible.length) return null;
  const latest = visible.filter(change => latestIds.has(change.id));
  const earlier = visible.filter(change => !latestIds.has(change.id));
  function renderBatch(batch: ChangeBatch) {
    const [change] = batch;
    const reviewable = isReviewableChange(change);
    const verification = change.verification;
    const restored = verification?.rollback === "restored";
    const repairable = canContinue && latestIds.has(change.id) && change.status === "failed" && restored;
    const title = verification?.rollback === "incomplete" ? "回滚需要处理"
      : change.status === "rolled_back" ? "变更已回滚"
      : verification?.status === "blocked" ? "预检未通过"
      : reviewable ? "变更待审核"
      : restored && verification.timed_out ? "测试超时，变更已回滚"
      : restored && verification.status === "failed" ? "测试失败，变更已回滚"
      : restored ? "变更已恢复"
      : verification?.status === "failed" ? "变更验证失败"
      : change.status === "failed" ? "应用未成功"
      : change.status === "applied" ? "变更已应用" : "变更记录";
    const tone = change.status === "failed" || verification?.rollback === "incomplete" ? "failed"
      : reviewable ? "attention"
      : verification?.status === "passed" && change.status === "applied" ? "passed" : "plain";
    return (
      <MessageCard key={change.id} title={title} icon={restored ? "refresh" : "diff"} tone={tone}
        status={batch.length > 1 ? `${batch.length} 个文件` : undefined}
        actions={repairable ? <button type="button" className="btn btn-primary btn-xs" disabled={busy}
          onClick={() => onRepair(change)}>带着验证结果继续修复</button> : undefined}>
        <ul className="flux-message-file-list">
          {batch.map(file => (
            <li key={file.id} className="flux-message-file">
              <span><code title={file.file_path}>{file.file_path}</code><small>+{file.added_lines} · −{file.removed_lines}</small></span>
              <button type="button" className={`btn btn-xs ${reviewable ? "btn-primary" : "btn-ghost"}`}
                onClick={() => onReview(file)} aria-label={`${reviewable ? "在 IDE 审核" : "查看 Diff"} ${file.file_path}`}>
                {reviewable ? "在 IDE 审核" : "查看 Diff"}
              </button>
            </li>
          ))}
        </ul>
        {(!reviewable || verification) && <ProposalVerification change={change} />}
      </MessageCard>
    );
  }
  return (
    <section className="flux-message-changes" aria-label="当前任务的变更">
      {groupVerificationBatches(latest).map(renderBatch)}
      {earlier.length > 0 && <details className="flux-message-older">
        <summary>查看较早提案（{earlier.length}）</summary>
        {groupVerificationBatches(earlier).map(renderBatch)}
      </details>}
    </section>
  );
}
