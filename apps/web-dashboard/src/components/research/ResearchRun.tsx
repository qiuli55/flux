import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";

import { DecodedText } from "./DecodedText";
import {
  CheckBadge,
  ChevronIcon,
  PillCheck,
  ResearchHeaderIcon,
  ResearchStepIcon,
  SplitIcon,
} from "./icons";
import type {
  ResearchAnswer,
  ResearchRunProps,
  ResearchTask,
} from "./types";

import "./research-run.css";

export function formatDuration(ms: number): string {
  return `${(Math.max(0, ms) / 1000).toFixed(1)}s`;
}

export function formatTokens(tokens: number): string {
  return tokens < 1000 ? String(Math.max(0, Math.round(tokens))) : `${(tokens / 1000).toFixed(1)}k`;
}

function Elbow({ variant }: { variant: "task" | "step" }) {
  return (
    <svg
      className={`rr-elbow rr-elbow-${variant}`}
      viewBox={variant === "task" ? "0 0 30 19" : "0 0 26 16"}
      aria-hidden="true"
    >
      <path
        d={
          variant === "task"
            ? "M1 0V10Q1 18 9 18H23"
            : "M1 0V8Q1 15 8 15H25"
        }
        pathLength={1}
      />
    </svg>
  );
}

function TaskNode({ task }: { task: ResearchTask }) {
  const [open, setOpen] = useState(false);
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const maskId = `rr-sub-${uid}`;
  const done = task.status === "done";
  const steps = task.steps ?? [];
  const toggle = () => setOpen((value) => !value);

  return (
    <li className={`rr-task${done ? " is-done" : ""}${open ? " is-open" : ""}`}>
      <Elbow variant="task" />
      <div
        className="rr-task-row"
        data-rr-anchor=""
        role={done ? "button" : undefined}
        tabIndex={done ? 0 : undefined}
        aria-expanded={done ? open : undefined}
        onClick={done ? toggle : undefined}
        onKeyDown={
          done
            ? (event) => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  toggle();
                }
              }
            : undefined
        }
      >
        <span className={`rr-ring${done ? " is-ok" : ""}`} aria-hidden="true" />
        <span className="rr-task-title">
          <DecodedText text={task.title} durationMs={620} />
        </span>
        <span className="rr-dur">{formatDuration(task.elapsedMs ?? 0)}</span>
        <span className="rr-chev" aria-hidden="true">
          <ChevronIcon />
        </span>
      </div>

      <div className="rr-steps">
        <svg
          className="rr-subtrunk"
          viewBox="0 0 2 100"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <defs>
            <mask
              id={maskId}
              maskUnits="userSpaceOnUse"
              x="0"
              y="0"
              width="2"
              height="100"
            >
              <line
                className="reveal"
                x1="1"
                y1="0"
                x2="1"
                y2="100"
                pathLength={1}
              />
            </mask>
          </defs>
          <line
            x1="1"
            y1="0"
            x2="1"
            y2="100"
            stroke="var(--rr-accent)"
            strokeWidth={1.6}
            mask={`url(#${maskId})`}
            vectorEffect="non-scaling-stroke"
          />
        </svg>
        <ol className="rr-steps-inner">
          {steps.map((step) => (
            <li className="rr-step" key={step.id}>
              <Elbow variant="step" />
              <span className="rr-step-ico">
                <ResearchStepIcon name={step.icon} />
              </span>
              <span>
                <DecodedText text={step.label} durationMs={380} />
              </span>
            </li>
          ))}
          {!done && task.pending ? <PendingRow /> : null}
        </ol>
      </div>

      {done && task.finding ? (
        <div className="rr-finding">
          <span className="rr-check">
            <CheckBadge />
          </span>
          <span>
            <DecodedText text={task.finding} durationMs={420} />
          </span>
        </div>
      ) : null}
    </li>
  );
}

function PendingRow() {
  return (
    <li className="rr-loading" aria-hidden="true">
      <Elbow variant="step" />
      <span className="rr-ring" />
      <span className="rr-skel" />
    </li>
  );
}

function AnswerBlock({ answer }: { answer: ResearchAnswer }) {
  return (
    <div className="rr-answer">
      <div className="rr-answer-row" data-rr-anchor="">
        <span className="rr-check">
          <CheckBadge />
        </span>
        <b>Answer</b>
      </div>
      <p>
        <DecodedText text={answer.lead} durationMs={420} />
      </p>
      <ol className="rr-points">
        {answer.points.map((point, index) => (
          <li
            key={point}
            style={{ animationDelay: `${200 + index * 150}ms` }}
          >
            <i>{index + 1}</i>
            <span>
              <DecodedText text={point} durationMs={520} />
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function ResearchRun({
  question,
  tasks,
  status,
  metrics,
  answer,
  split,
  title = "Research run",
  subtitle,
  runningCount,
  onStop,
  onRestart,
  className,
}: ResearchRunProps) {
  const flowRef = useRef<HTMLDivElement>(null);
  const [trunkBottom, setTrunkBottom] = useState(0);
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const trunkMaskId = `rr-trunk-${uid}`;
  const done = status === "done";
  const stopped = status === "stopped";
  const liveCount =
    runningCount ??
    tasks.filter((task) => task.status === "running").length;
  const pillText = done ? "Done" : stopped ? "Stopped" : `${liveCount} working`;
  const action = status === "running" ? onStop : onRestart;
  const actionLabel = status === "running" ? "Stop" : "Restart";

  useLayoutEffect(() => {
    const flow = flowRef.current;
    if (!flow) return;

    const sync = () => {
      const anchors = flow.querySelectorAll<HTMLElement>("[data-rr-anchor]");
      const target = anchors[anchors.length - 1];
      if (!target) {
        setTrunkBottom((value) => (value === 0 ? value : 0));
        return;
      }
      const flowRect = flow.getBoundingClientRect();
      const targetRect = target.getBoundingClientRect();
      const next = Math.max(
        0,
        Math.round(flowRect.bottom - (targetRect.top + targetRect.height / 2)),
      );
      setTrunkBottom((value) => (value === next ? value : next));
    };

    sync();
    const observer =
      typeof ResizeObserver === "function" ? new ResizeObserver(sync) : null;
    observer?.observe(flow);
    window.addEventListener("resize", sync);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", sync);
    };
  }, [tasks.length, status, answer]);

  return (
    <article
      className={[
        "rr",
        done ? "is-done" : stopped ? "is-stopped" : "is-running",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
      aria-label={title}
    >
      <div className="rr-breathe">
        <header className="rr-top">
          <span className="rr-icon" aria-hidden="true">
            <ResearchHeaderIcon />
          </span>
          <div className="rr-titles">
            <h2 className="rr-title">{title}</h2>
            <p className="rr-sub">
              {subtitle ?? `${tasks.length} agents in parallel`}
            </p>
          </div>
          <span className="rr-pill" role="status">
            {done ? (
              <PillCheck />
            ) : (
              <i className="rr-dot" aria-hidden="true" />
            )}
            <span>{pillText}</span>
          </span>
        </header>

        <section className="rr-body">
          <div
            ref={flowRef}
            className="rr-flow draw"
            style={
              {
                "--rr-trunk-bottom": `${trunkBottom}px`,
              } as CSSProperties
            }
          >
            <div className="rr-trunk-wrap" aria-hidden="true">
              <svg
                className="rr-trunk"
                viewBox="0 0 2 100"
                preserveAspectRatio="none"
              >
                <defs>
                  <mask
                    id={trunkMaskId}
                    maskUnits="userSpaceOnUse"
                    x="0"
                    y="0"
                    width="2"
                    height="100"
                  >
                    <line
                      className="reveal"
                      x1="1"
                      y1="0"
                      x2="1"
                      y2="100"
                      pathLength={1}
                    />
                  </mask>
                </defs>
                <line
                  className="dash"
                  x1="1"
                  y1="0"
                  x2="1"
                  y2="100"
                  mask={`url(#${trunkMaskId})`}
                />
              </svg>
            </div>

            <div className="rr-q">
              <p>
                <DecodedText text={question} durationMs={700} />
              </p>
            </div>

            {split ? (
              <div className="rr-split">
                <SplitIcon />
                <span>
                  <DecodedText text={split} durationMs={520} />
                </span>
              </div>
            ) : null}

            <ol className="rr-tree">
              {tasks.map((task) => (
                <TaskNode task={task} key={task.id} />
              ))}
            </ol>

            {answer ? <AnswerBlock answer={answer} /> : null}
          </div>
        </section>

        <footer className="rr-foot">
          <dl className="rr-metrics">
            <div>
              <dt>Time</dt>
              <dd>{formatDuration(metrics.elapsedMs)}</dd>
            </div>
            <div>
              <dt>Sources</dt>
              <dd>{Math.max(0, Math.round(metrics.sources))}</dd>
            </div>
            <div>
              <dt>Tokens</dt>
              <dd>{formatTokens(metrics.tokens)}</dd>
            </div>
          </dl>
          {action ? (
            <button className="rr-stop" type="button" onClick={action}>
              {actionLabel}
            </button>
          ) : null}
        </footer>
      </div>
    </article>
  );
}
