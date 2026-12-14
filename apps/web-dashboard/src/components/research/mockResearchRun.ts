import { useCallback, useLayoutEffect, useRef, useState } from "react";

import type {
  ResearchAnswer,
  ResearchMetrics,
  ResearchRunStatus,
  ResearchStep,
  ResearchStepIcon,
  ResearchTask,
} from "./types";

interface MockTaskSpec {
  id: string;
  title: string;
  durationMs: number;
  finding: string;
  steps: Array<{ icon: ResearchStepIcon; label: string }>;
}

/** 与参考实现一致的 mock 数据；后续可替换为真实并行任务事件。 */
export const MOCK_RESEARCH: {
  question: string;
  split: string;
  tasks: MockTaskSpec[];
  answer: ResearchAnswer;
} = {
  question: "Which e-bike under $2,000 suits a 15 km hilly commute?",
  split: "Split into 3 parallel tasks",
  tasks: [
    {
      id: "torque",
      title: "Compare motor torque on climbs",
      durationMs: 4700,
      finding: "3 bikes over 80 Nm",
      steps: [
        { icon: "search", label: "Searching mid-drive torque tests" },
        { icon: "reviews", label: "Reading 6 reviews" },
        { icon: "table", label: "Extracting torque figures" },
      ],
    },
    {
      id: "range",
      title: "Check real-world battery range",
      durationMs: 6000,
      finding: "All 3 cover 30 km on one charge",
      steps: [
        { icon: "search", label: "Searching owner range reports" },
        { icon: "clock", label: "Retried after rate limit" },
        { icon: "reviews", label: "Reading 4 long-term tests" },
      ],
    },
    {
      id: "price",
      title: "Find prices and warranty terms",
      durationMs: 4300,
      finding: "Best price $1,849",
      steps: [
        { icon: "search", label: "Searching 5 retailers" },
        { icon: "tag", label: "Comparing prices" },
        { icon: "shield", label: "Reading warranty terms" },
      ],
    },
  ],
  answer: {
    lead: "The Vela Trail fits best:",
    points: [
      "Its 85 Nm mid-drive handles the climbs",
      "The battery covers the 30 km round trip with charge to spare",
      "It costs $1,849 with a 2-year warranty",
    ],
  },
};

/** 任务行错峰出现：0.7s / 1.05s / 1.4s。 */
export const TASK_START_MS = [700, 1050, 1400] as const;
export const STEP_START_MS = [520, 1250, 1980] as const;
export const LOADING_AT_MS = 2700;
const METRICS_START_MS = 900;
const METRICS_TICK_MS = 200;
const ELAPSED_TICK_MS = 100;

export interface MockResearchRunState {
  runId: number;
  status: ResearchRunStatus;
  question: string;
  split: string | null;
  tasks: ResearchTask[];
  answer: ResearchAnswer | null;
  metrics: ResearchMetrics;
  runningCount: number;
  restart: () => void;
  stop: () => void;
}

/**
 * 用定时器模拟真实的并行任务事件流：
 * 任务各自开始、步骤陆续追加、耗时实时增长，全部结束后给出答案。
 * 组件本身是纯渲染的，接入真实事件时只需替换这个 hook。
 */
export function useMockResearchRun(): MockResearchRunState {
  const [runId, setRunId] = useState(0);
  const [status, setStatus] = useState<ResearchRunStatus>("running");
  const [split, setSplit] = useState<string | null>(null);
  const [tasks, setTasks] = useState<ResearchTask[]>([]);
  const [answer, setAnswer] = useState<ResearchAnswer | null>(null);
  const [metrics, setMetrics] = useState<ResearchMetrics>({
    elapsedMs: 0,
    sources: 0,
    tokens: 0,
  });
  const [runningCount, setRunningCount] = useState(MOCK_RESEARCH.tasks.length);

  const tokenRef = useRef(0);
  const timeoutsRef = useRef<number[]>([]);
  const intervalsRef = useRef<number[]>([]);
  const startedAtRef = useRef<Record<string, number>>({});
  const completedRef = useRef(0);
  const metricsActiveRef = useRef(true);

  const clearTimers = useCallback(() => {
    for (const id of timeoutsRef.current) window.clearTimeout(id);
    for (const id of intervalsRef.current) window.clearInterval(id);
    timeoutsRef.current = [];
    intervalsRef.current = [];
  }, []);

  const start = useCallback(() => {
    clearTimers();
    const token = ++tokenRef.current;
    const alive = () => token === tokenRef.current;
    const at = (delay: number, run: () => void) => {
      const id = window.setTimeout(() => {
        if (alive()) run();
      }, delay);
      timeoutsRef.current.push(id);
    };

    startedAtRef.current = {};
    completedRef.current = 0;
    metricsActiveRef.current = true;
    setRunId(token);
    setStatus("running");
    setSplit(null);
    setTasks([]);
    setAnswer(null);
    setMetrics({ elapsedMs: 0, sources: 0, tokens: 0 });
    setRunningCount(MOCK_RESEARCH.tasks.length);

    at(260, () => setSplit(MOCK_RESEARCH.split));

    const elapsedId = window.setInterval(() => {
      if (!alive()) return;
      const now = Date.now();
      setTasks((current) => {
        let changed = false;
        const next = current.map((task) => {
          if (task.status !== "running") return task;
          const startedAt = startedAtRef.current[task.id];
          if (startedAt == null) return task;
          const elapsedMs = Math.max(0, now - startedAt);
          if (elapsedMs === task.elapsedMs) return task;
          changed = true;
          return { ...task, elapsedMs };
        });
        return changed ? next : current;
      });
    }, ELAPSED_TICK_MS);
    intervalsRef.current.push(elapsedId);

    at(METRICS_START_MS, () => {
      const tick = () => {
        if (!alive() || !metricsActiveRef.current) return;
        setMetrics((current) => ({
          elapsedMs: current.elapsedMs + METRICS_TICK_MS,
          sources:
            current.sources + (Math.random() < 0.6 ? 1 : 0),
          tokens:
            current.tokens + 250 + Math.floor(Math.random() * 300),
        }));
      };
      tick();
      const id = window.setInterval(tick, METRICS_TICK_MS);
      intervalsRef.current.push(id);
    });

    MOCK_RESEARCH.tasks.forEach((spec, index) => {
      at(TASK_START_MS[index] ?? 0, () => {
        startedAtRef.current[spec.id] = Date.now();
        setTasks((current) => [
          ...current,
          {
            id: spec.id,
            title: spec.title,
            status: "running",
            steps: [],
            elapsedMs: 0,
            pending: false,
          },
        ]);

        at(LOADING_AT_MS, () => {
          setTasks((current) =>
            current.map((task) =>
              task.id === spec.id ? { ...task, pending: true } : task,
            ),
          );
        });

        spec.steps.forEach((step, stepIndex) => {
          at(STEP_START_MS[stepIndex] ?? 0, () => {
            const next: ResearchStep = {
              id: `${spec.id}-${stepIndex}`,
              icon: step.icon,
              label: step.label,
            };
            setTasks((current) =>
              current.map((task) =>
                task.id === spec.id
                  ? { ...task, steps: [...(task.steps ?? []), next] }
                  : task,
              ),
            );
          });
        });

        at(spec.durationMs, () => {
          setTasks((current) =>
            current.map((task) =>
              task.id === spec.id
                ? {
                    ...task,
                    status: "done",
                    pending: false,
                    elapsedMs: spec.durationMs,
                    finding: spec.finding,
                  }
                : task,
            ),
          );
          completedRef.current += 1;
          setRunningCount(
            Math.max(0, MOCK_RESEARCH.tasks.length - completedRef.current),
          );

          if (completedRef.current === MOCK_RESEARCH.tasks.length) {
            at(450, () => {
              metricsActiveRef.current = false;
              setAnswer(MOCK_RESEARCH.answer);
              setStatus("done");
            });
          }
        });
      });
    });
  }, [clearTimers]);

  const stop = useCallback(() => {
    tokenRef.current += 1;
    clearTimers();
    metricsActiveRef.current = false;
    setStatus("stopped");
  }, [clearTimers]);

  useLayoutEffect(() => {
    start();
    return () => {
      tokenRef.current += 1;
      clearTimers();
    };
  }, [start, clearTimers]);

  return {
    runId,
    status,
    question: MOCK_RESEARCH.question,
    split,
    tasks,
    answer,
    metrics,
    runningCount,
    restart: start,
    stop,
  };
}
