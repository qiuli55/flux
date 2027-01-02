/**
 * Codex 式流式时间线（Solo 与 IDE 共用）。
 *
 * 一条连续工作流：思考 / 命令 / 正文都在同一列里按时间顺序排，
 * 过程行是 `•` 引导的紧凑行而不是消息块；命令 stdout 运行中逐行跟进，
 * 结束后收起到最后一行，点开可回看完整输出；底部是 Working 状态行。
 */
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";

import { Kbd } from "../aui/kbd-clean";
import { ThinkingLoader } from "../aui/thinking-loader-clean";
import { ToolCallCard } from "../aui/tool-call-card-clean";
import { DecodedText } from "./DecodedText";
import { RichMarkdownView } from "../generative/GenerativeWidgets";
import {
  formatElapsed,
  formatStepDuration,
  type StreamSnapshot,
  type StreamStage,
  type StreamTextStage,
  type StreamThoughtStage,
  type StreamToolStage,
  type StreamToolStatus,
} from "./streamModel";
import "./stream-timeline.css";

function StatusMark({ status }: { status: StreamToolStatus }) {
  if (status === "running") return <span className="stx-dot" aria-label="运行中" />;
  if (status === "failed") return <span className="stx-mark is-fail" aria-label="失败">✗</span>;
  if (status === "stopped") return <span className="stx-mark is-stop" aria-label="已停止">–</span>;
  return <span className="stx-mark is-ok" aria-label="完成">✓</span>;
}

/** 进行中的计时：只有 live 时才每秒推一次，结束后用阶段自己的 endedAt 冻结。 */
function useTicker(active: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return now;
}

/**
 * 思考行：单行斜体弱色（Codex 的推理行），结束后更淡。
 * 文字直接跟在 `•` 后面，超长时省略；点开可看完整推理。
 */
export function StepThink({ stage }: { stage: StreamThoughtStage }) {
  const [manual, setManual] = useState<boolean | null>(null);
  const expanded = manual ?? false;
  const duration = (stage.endedAt ?? Date.now()) - stage.startedAt;
  const label = stage.text || (stage.active ? "Thinking…" : "Thought");
  // 还在思考但一个字都没吐：用 affectUI 的 ThinkingLoader 给出「正在想」的动效，
  // 一旦有文字就落成 Codex 式的单行推理文本（流式文字不做解码，保持可读）。
  if (stage.active && !stage.text) {
    return (
      <div className="stx-step stx-think is-run">
        <ThinkingLoader size="sm" variant="plain" />
      </div>
    );
  }
  return (
    <div className={`stx-step stx-think${stage.active ? " is-run" : " is-done"}`}>
      <button
        type="button"
        className="stx-line"
        aria-expanded={expanded}
        onClick={() => setManual(!expanded)}
      >
        <span className={`stx-think-text${expanded ? " is-open" : ""}`}>{label}</span>
        {!stage.active && duration >= 1000 ? (
          <span className="stx-dur">{formatStepDuration(duration)}</span>
        ) : null}
        {stage.text ? <span className="stx-chev" aria-hidden="true">⌄</span> : null}
      </button>
      {expanded && stage.text ? (
        <div className="stx-think-body">{stage.text}</div>
      ) : null}
    </div>
  );
}

/** 命令行的展示标题：取首行，过长截断。 */
function commandTitle(step: StreamToolStage["step"]): string {
  const first = step.detail.split("\n")[0]?.trim() ?? "";
  return first || step.name || "command";
}

/** 命令行的展开内容：参数 + 文件 + 输出。 */
function StepBody({ step }: { step: StreamToolStage["step"] }) {
  const title = commandTitle(step);
  return (
    <div className="stx-body">
      {step.detail.trim() && step.detail.trim() !== title ? (
        <pre className="stx-params">{step.detail}</pre>
      ) : null}
      {step.paths.length > 0 ? (
        <div className="stx-paths">文件 · {step.paths.slice(0, 3).join(", ")}</div>
      ) : null}
      {step.output ? <pre className="stx-output">{step.output}</pre> : null}
    </div>
  );
}

/**
 * 命令步骤：`• $ cmd` + ✓/✗ + 用时。
 *
 * 运行中把 stdout 逐行铺在行下（Codex 的核心体验）；结束后收起到最后一行，
 * 点行展开完整输出。stdout 增量已经由 store 合并到 step.output。
 */
export function StepExec({ stage }: { stage: StreamToolStage }) {
  const [open, setOpen] = useState(false);
  const running = stage.step.status === "running";
  const now = useTicker(running);
  const duration = (stage.endedAt ?? now) - stage.startedAt;
  const lines = useMemo(() => {
    const raw = stage.step.output;
    if (!raw) return [];
    const split = raw.replace(/\r\n/g, "\n").split("\n");
    if (split.length > 1 && split[split.length - 1] === "") split.pop();
    return split;
  }, [stage.step.output]);
  // 运行中实时跟进最后几行；结束后只留最后一行。展开时整段输出交给 StepBody，
  // 否则最后一行会同时出现在收起行和完整输出里。
  const visible = open ? [] : running ? lines.slice(-6) : lines.slice(-1);
  return (
    <div className={`stx-step stx-exec is-${stage.step.status}`}>
      <button
        type="button"
        className="stx-line"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <StatusMark status={stage.step.status} />
        <span className="stx-cmd">
          <DecodedText text={`$ ${commandTitle(stage.step)}`} durationMs={280} />
        </span>
        <span className="stx-dur">{formatStepDuration(duration)}</span>
        <span className="stx-chev" aria-hidden="true">⌄</span>
      </button>
      {visible.length > 0 ? (
        <div className={`stx-live${running ? " is-live" : ""}`}>
          {visible.map((line, index) => (
            <div className="stx-out-line" key={`${index}-${line.slice(0, 24)}`}>
              {line || " "}
            </div>
          ))}
          {!running && lines.length > 1 ? (
            <button type="button" className="stx-more" onClick={() => setOpen(true)}>
              … 共 {lines.length} 行输出
            </button>
          ) : null}
        </div>
      ) : null}
      {open ? (
        <>
          <StepBody step={stage.step} />
          {lines.length > 1 ? (
            <button type="button" className="stx-more stx-collapse" onClick={() => setOpen(false)}>
              收起输出
            </button>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

/** 工具步骤：affectUI ToolCallCard，一行内给出名称、摘要、状态与用时，展开看参数与结果。 */
export function StepTool({ stage }: { stage: StreamToolStage }) {
  const { step } = stage;
  const running = step.status === "running";
  const duration = Math.max(0, (stage.endedAt ?? stage.startedAt) - stage.startedAt);
  const detail = step.detail.trim();
  const summary = detail
    ? detail.split("\n")[0]
    : step.paths.length > 0
      ? `文件 · ${step.paths.slice(0, 3).join(", ")}`
      : undefined;
  // 停止不是失败，但同样没有结果；用 error 状态把原因说清楚，避免显示成已完成。
  const error =
    step.status === "failed"
      ? step.output.trim() || "工具调用失败"
      : step.status === "stopped"
        ? "已停止，未拿到结果"
        : undefined;
  return (
    <ToolCallCard
      name={step.name || "tool"}
      summary={summary ? <DecodedText text={summary} durationMs={280} /> : undefined}
      status={toolStatus(step.status)}
      args={toolArgs(step)}
      result={step.status === "failed" ? undefined : step.output || undefined}
      error={error}
      startedAt={stage.startedAt || undefined}
      duration={running ? undefined : duration}
    />
  );
}

function toolStatus(status: StreamToolStatus): "running" | "success" | "error" {
  if (status === "running") return "running";
  return status === "done" ? "success" : "error";
}

/** 工具参数多数是 JSON 字符串；解析失败时按原文展示，不猜结构。 */
function toolArgs(step: StreamToolStage["step"]): unknown {
  const detail = step.detail.trim();
  let input: unknown = detail || undefined;
  if (detail.startsWith("{") || detail.startsWith("[")) {
    try {
      input = JSON.parse(detail);
    } catch {
      // 不是合法 JSON：保留原文
    }
  }
  if (step.paths.length === 0) return input;
  return { input, paths: step.paths };
}

/** 助手正文：流式中带光标，结束后落定为普通 Markdown。 */
export function StreamText({ stage, streaming }: { stage: StreamTextStage; streaming: boolean }) {
  return (
    <div className={`stx-text${streaming ? " is-streaming" : ""}`}>
      <RichMarkdownView content={stage.text} />
      {streaming ? <span className="stx-caret" aria-hidden="true" /> : null}
    </div>
  );
}

function StageRow({ stage, last, live }: { stage: StreamStage; last: boolean; live: boolean }) {
  if (stage.type === "thought") return <StepThink stage={stage} />;
  if (stage.type === "tool") {
    return stage.step.category === "command" ? <StepExec stage={stage} /> : <StepTool stage={stage} />;
  }
  return <StreamText stage={stage} streaming={live && last} />;
}

/** Esc 停止本轮：只在本轮进行中生效，避免和页面上其它 Esc 行为打架。 */
function useEscapeStop(live: boolean, onStop?: () => void) {
  useEffect(() => {
    if (!onStop) return;
    const handler = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !live) return;
      // 输入框里按 Esc 也可能是在取消输入法 / 关闭浮层：只认没有其它消费方的 Esc
      if (event.defaultPrevented) return;
      event.preventDefault();
      onStop();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onStop, live]);
}

/** 等待首轮响应时的轮播提示（TRAE 对话响应轮播内容）：轻量、每 4s 换一条。 */
const WAITING_TIPS = [
  "按 Esc 可以随时停止本轮执行",
  "命令输出会逐行实时更新，不用等结束",
  "在 设置 · 团队模式 里配置子 Agent，对话里就能多 Agent 协同",
  "引用一条消息，可以让回答更聚焦",
  "Plan 模式只读分析，不会改文件或执行命令",
];

function WaitingTip({ active }: { active: boolean }) {
  const [index, setIndex] = useState(0);
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setIndex((i) => (i + 1) % WAITING_TIPS.length), 4000);
    return () => window.clearInterval(timer);
  }, [active]);
  if (!active) return null;
  return (
    <div className="stx-tip" key={index}>
      {WAITING_TIPS[index]}
    </div>
  );
}

/** 底部状态行：Working…（shimmer 扫光）+ 用时（数字滚动）+ 停止（Kbd Esc）。 */
export function StreamStatusLine({
  snapshot,
  onStop,
  stopping = false,
}: {
  snapshot: StreamSnapshot;
  onStop?: () => void;
  stopping?: boolean;
}) {
  const now = useTicker(snapshot.live);
  const elapsed = (snapshot.endedAt ?? now) - snapshot.startedAt;
  useEscapeStop(snapshot.live, onStop);
  return (
    <>
      <div className={`stx-status${snapshot.live ? " is-live" : ""}`}>
      {snapshot.live ? (
        <>
          <span className="stx-work">
            <span className="stx-work-label">Working…</span>
          </span>
          {snapshot.startedAt > 0 ? (
            <span className="stx-elapsed">{formatElapsed(elapsed)}</span>
          ) : null}
          {onStop ? (
            <button
              type="button"
              className="stx-stop"
              onClick={onStop}
              disabled={stopping}
              title="停止本轮执行（Esc）"
            >
              {stopping ? "停止中…" : "停止"}
              <Kbd keys={["esc"]} />
            </button>
          ) : null}
        </>
      ) : (
        <>
          <span className={`stx-done${snapshot.stopped ? " is-stop" : snapshot.error ? " is-fail" : " is-ok"}`}>
            {snapshot.stopped ? "已停止" : snapshot.error ? "已中断" : "完成"}
          </span>
          {snapshot.startedAt > 0 ? <span className="stx-elapsed">{formatElapsed(elapsed)}</span> : null}
        </>
      )}
      </div>
      <WaitingTip active={snapshot.live && snapshot.stages.length === 0} />
    </>
  );
}

/** 本轮结束后的过程摘要（TRAE 式节点自动折叠）：✓ N 步 · 耗时，点击展开/收起。 */
function FoldSummary({
  snapshot,
  open,
  onToggle,
}: {
  snapshot: StreamSnapshot;
  open: boolean;
  onToggle: () => void;
}) {
  const steps = snapshot.stages.filter((stage) => stage.type !== "text").length;
  const elapsed = (snapshot.endedAt ?? Date.now()) - snapshot.startedAt;
  return (
    <button type="button" className="stx-fold" aria-expanded={open} onClick={onToggle}>
      <span className={`stx-mark ${snapshot.error ? "is-fail" : "is-ok"}`}>
        {snapshot.error ? "✗" : "✓"}
      </span>
      <span className="stx-fold-text">
        执行过程 · {steps} 步{snapshot.startedAt > 0 ? ` · ${formatElapsed(elapsed)}` : ""}
      </span>
      <span className={`stx-chev${open ? " is-open" : ""}`} aria-hidden="true">⌄</span>
    </button>
  );
}

export interface StreamTimelineProps {
  snapshot: StreamSnapshot;
  /** 是否在时间线底部渲染状态行（IDE 用；Solo 把它固定在聊天底部，不重复） */
  showStatus?: boolean;
  /** 停止本轮：Esc 或按钮触发 */
  onStop?: () => void;
  /** 停止请求是否正在进行 */
  stopping?: boolean;
  className?: string;
}

/** 一条连续工作流（可选带底部状态行）。 */
export function StreamTimeline({
  snapshot,
  showStatus = true,
  onStop,
  stopping = false,
  className,
}: StreamTimelineProps) {
  useEscapeStop(showStatus && snapshot.live, onStop);

  // TRAE 式节点自动折叠：本轮结束后过程行收成一条摘要；新一轮开始恢复展开
  const [manualOpen, setManualOpen] = useState<boolean | null>(null);
  const wasLive = useRef(snapshot.live);
  useEffect(() => {
    if (snapshot.live && !wasLive.current) setManualOpen(null);
    wasLive.current = snapshot.live;
  }, [snapshot.live]);

  if (snapshot.stages.length === 0 && snapshot.errors.length === 0 && !snapshot.live) {
    return null;
  }

  const lastStage = snapshot.stages[snapshot.stages.length - 1];
  const collapsible = !snapshot.live && snapshot.stages.length > 2;
  const folded = collapsible && manualOpen !== true;
  return (
    <div className={`stx${className ? ` ${className}` : ""}`}>
      <div className="stx-wf">
        {collapsible ? (
          <FoldSummary
            snapshot={snapshot}
            open={!folded}
            onToggle={() => setManualOpen(folded ? true : false)}
          />
        ) : null}
        {folded
          ? null
          : snapshot.stages.map((stage, index) => (
              <div className="stx-row" style={{ "--stx-i": Math.min(index, 5) } as CSSProperties} key={stage.id}>
                <StageRow stage={stage} last={stage === lastStage} live={snapshot.live} />
              </div>
            ))}
        {snapshot.errors.map((line) => (
          <div className="stx-error" key={line.id} role="alert">
            {line.text}
          </div>
        ))}
      </div>
      {showStatus ? (
        <StreamStatusLine snapshot={snapshot} onStop={onStop} stopping={stopping} />
      ) : null}
    </div>
  );
}

export default StreamTimeline;
