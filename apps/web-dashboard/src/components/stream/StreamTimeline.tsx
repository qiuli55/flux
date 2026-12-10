/**
 * Codex 式流式时间线（Solo 与 IDE 共用）。
 *
 * 一条连续工作流：思考 / 命令 / 正文都在同一列里按时间顺序排，
 * 过程行是 `•` 引导的紧凑行而不是消息块；命令 stdout 运行中逐行跟进，
 * 结束后收起到最后一行，点开可回看完整输出；底部是 Working 状态行。
 */
import { useEffect, useMemo, useState } from "react";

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

function toolTitle(step: StreamToolStage["step"]): string {
  if (step.name && step.name !== "tool") return step.name;
  return step.detail.split("\n")[0]?.trim() || "tool";
}

/** 命令 / 工具行共用的展开内容：参数 + 文件 + 输出。 */
function StepBody({ step }: { step: StreamToolStage["step"] }) {
  const title = step.category === "command" ? commandTitle(step) : toolTitle(step);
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
        <span className="stx-cmd">$ {commandTitle(stage.step)}</span>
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

/** 工具步骤：`• name detail` 单行，点开看参数与输出。 */
export function StepTool({ stage }: { stage: StreamToolStage }) {
  const [open, setOpen] = useState(false);
  const running = stage.step.status === "running";
  const now = useTicker(running);
  const duration = (stage.endedAt ?? now) - stage.startedAt;
  return (
    <div className={`stx-step stx-tool is-${stage.step.status}`}>
      <button
        type="button"
        className="stx-line"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <StatusMark status={stage.step.status} />
        <span className="stx-tool-name">{toolTitle(stage.step)}</span>
        {stage.step.detail.trim() && stage.step.detail.trim() !== toolTitle(stage.step) ? (
          <span className="stx-tool-detail">{stage.step.detail.split("\n")[0]}</span>
        ) : null}
        <span className="stx-dur">{formatStepDuration(duration)}</span>
        <span className="stx-chev" aria-hidden="true">⌄</span>
      </button>
      {open ? <StepBody step={stage.step} /> : null}
    </div>
  );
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

/** 底部状态行：Working…（扫光）+ 用时 + 停止（Esc）。 */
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
    <div className={`stx-status${snapshot.live ? " is-live" : ""}`}>
      {snapshot.live ? (
        <>
          <span className="stx-work">Working…</span>
          {snapshot.startedAt > 0 ? <span className="stx-elapsed">{formatElapsed(elapsed)}</span> : null}
          {onStop ? (
            <button
              type="button"
              className="stx-stop"
              onClick={onStop}
              disabled={stopping}
              title="停止本轮执行（Esc）"
            >
              {stopping ? "停止中…" : "停止"}
              <kbd>Esc</kbd>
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

  if (snapshot.stages.length === 0 && snapshot.errors.length === 0 && !snapshot.live) {
    return null;
  }

  const lastStage = snapshot.stages[snapshot.stages.length - 1];
  return (
    <div className={`stx${className ? ` ${className}` : ""}`}>
      <div className="stx-wf">
        {snapshot.stages.map((stage) => (
          <StageRow key={stage.id} stage={stage} last={stage === lastStage} live={snapshot.live} />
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
