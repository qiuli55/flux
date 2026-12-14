// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { formatDuration, formatTokens } from "./ResearchRun";
import { ResearchRun } from "./ResearchRun";
import { useMockResearchRun } from "./mockResearchRun";
import type { ResearchAnswer, ResearchTask } from "./types";

const QUESTION = "Which e-bike under $2,000 suits a 15 km hilly commute?";
const SPLIT = "Split into 3 parallel tasks";

const ANSWER: ResearchAnswer = {
  lead: "The Vela Trail fits best:",
  points: [
    "Its 85 Nm mid-drive handles the climbs",
    "The battery covers the 30 km round trip with charge to spare",
    "It costs $1,849 with a 2-year warranty",
  ],
};

const DONE_TASKS: ResearchTask[] = [
  {
    id: "torque",
    title: "Compare motor torque on climbs",
    status: "done",
    elapsedMs: 4700,
    finding: "3 bikes over 80 Nm",
    steps: [
      { id: "t-1", icon: "search", label: "Searching mid-drive torque tests" },
      { id: "t-2", icon: "reviews", label: "Reading 6 reviews" },
    ],
  },
  {
    id: "range",
    title: "Check real-world battery range",
    status: "done",
    elapsedMs: 6000,
    finding: "All 3 cover 30 km on one charge",
    steps: [],
  },
  {
    id: "price",
    title: "Find prices and warranty terms",
    status: "done",
    elapsedMs: 4300,
    finding: "Best price $1,849",
    steps: [],
  },
];

const METRICS = { elapsedMs: 7400, sources: 4, tokens: 3400 };

function installMatchMedia(reducedMotion: boolean) {
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    writable: true,
    value: (query: string) => ({
      matches: reducedMotion && query.includes("prefers-reduced-motion"),
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
}

beforeEach(() => {
  installMatchMedia(true);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("ResearchRun", () => {
  it("renders the finished tree, findings, answer and metrics", () => {
    render(
      <ResearchRun
        question={QUESTION}
        split={SPLIT}
        tasks={DONE_TASKS}
        answer={ANSWER}
        status="done"
        metrics={METRICS}
        subtitle="3 agents in parallel"
        onRestart={vi.fn()}
      />,
    );

    expect(screen.getByRole("heading", { name: "Research run" })).toBeTruthy();
    expect(screen.getByText("3 agents in parallel")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toContain("Done");
    expect(screen.getByText(QUESTION)).toBeTruthy();
    expect(screen.getByText(SPLIT)).toBeTruthy();

    for (const task of DONE_TASKS) {
      expect(screen.getByText(task.title)).toBeTruthy();
      expect(screen.getByText(task.finding!)).toBeTruthy();
    }

    expect(screen.getByText("Answer")).toBeTruthy();
    expect(screen.getByText(ANSWER.lead)).toBeTruthy();
    for (const point of ANSWER.points) {
      expect(screen.getByText(point)).toBeTruthy();
    }

    expect(screen.getByText("7.4s")).toBeTruthy();
    expect(screen.getByText("4")).toBeTruthy();
    expect(screen.getByText("3.4k")).toBeTruthy();
    expect(screen.queryByText("Stop")).toBeNull();
    expect(screen.getByRole("button", { name: "Restart" })).toBeTruthy();
  });

  it("expands and collapses a finished task's steps", () => {
    render(
      <ResearchRun
        question={QUESTION}
        tasks={DONE_TASKS}
        status="done"
        metrics={METRICS}
      />,
    );

    const row = screen.getByRole("button", {
      name: /Compare motor torque on climbs/,
    });
    expect(row.getAttribute("aria-expanded")).toBe("false");
    expect(row.closest(".rr-task")?.className).not.toContain("is-open");

    fireEvent.click(row);
    expect(row.getAttribute("aria-expanded")).toBe("true");
    expect(row.closest(".rr-task")?.className).toContain("is-open");

    fireEvent.keyDown(row, { key: "Enter" });
    expect(row.getAttribute("aria-expanded")).toBe("false");
  });

  it("shows the live state while running and exposes Stop", () => {
    const onStop = vi.fn();
    const running: ResearchTask[] = [
      {
        id: "torque",
        title: "Compare motor torque on climbs",
        status: "running",
        elapsedMs: 1200,
        pending: true,
        steps: [
          { id: "t-1", icon: "search", label: "Searching mid-drive torque tests" },
        ],
      },
    ];
    const { container } = render(
      <ResearchRun
        question={QUESTION}
        split={SPLIT}
        tasks={running}
        status="running"
        metrics={{ elapsedMs: 1200, sources: 1, tokens: 640 }}
        runningCount={3}
        onStop={onStop}
      />,
    );

    expect(screen.getByRole("status").textContent).toContain("3 working");
    expect(screen.getByText("Searching mid-drive torque tests")).toBeTruthy();
    expect(container.querySelector(".rr-skel")).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: /Compare motor torque/ }),
    ).toBeNull();

    const stop = screen.getByRole("button", { name: "Stop" });
    fireEvent.click(stop);
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it("renders Stopped without an answer and offers Restart", () => {
    const onRestart = vi.fn();
    render(
      <ResearchRun
        question={QUESTION}
        tasks={DONE_TASKS.slice(0, 1)}
        status="stopped"
        metrics={METRICS}
        onStop={vi.fn()}
        onRestart={onRestart}
      />,
    );

    expect(screen.getByRole("status").textContent).toContain("Stopped");
    expect(screen.queryByText("Answer")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Restart" }));
    expect(onRestart).toHaveBeenCalledTimes(1);
  });

  it("formats durations and tokens", () => {
    expect(formatDuration(0)).toBe("0.0s");
    expect(formatDuration(4700)).toBe("4.7s");
    expect(formatTokens(999)).toBe("999");
    expect(formatTokens(1849)).toBe("1.8k");
    expect(formatTokens(3400)).toBe("3.4k");
  });
});

describe("useMockResearchRun", () => {
  it("staggers task starts at 0.7s / 1.05s / 1.4s and settles on the answer", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useMockResearchRun());

    expect(result.current.status).toBe("running");
    expect(result.current.tasks).toHaveLength(0);

    act(() => {
      vi.advanceTimersByTime(700);
    });
    expect(result.current.tasks.map((task) => task.id)).toEqual(["torque"]);

    act(() => {
      vi.advanceTimersByTime(350);
    });
    expect(result.current.tasks.map((task) => task.id)).toEqual([
      "torque",
      "range",
    ]);

    act(() => {
      vi.advanceTimersByTime(350);
    });
    expect(result.current.tasks.map((task) => task.id)).toEqual([
      "torque",
      "range",
      "price",
    ]);
    expect(result.current.split).toBe(SPLIT);

    act(() => {
      vi.advanceTimersByTime(6000);
    });
    expect(result.current.tasks.every((task) => task.status === "done")).toBe(
      true,
    );
    expect(result.current.status).toBe("running");

    act(() => {
      vi.advanceTimersByTime(200);
    });
    expect(result.current.status).toBe("done");
    expect(result.current.answer?.points).toHaveLength(3);
    expect(result.current.metrics.elapsedMs).toBeGreaterThan(0);
  });

  it("freezes the run when stopped", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useMockResearchRun());

    act(() => {
      vi.advanceTimersByTime(1200);
    });
    expect(result.current.tasks).toHaveLength(2);

    act(() => result.current.stop());
    expect(result.current.status).toBe("stopped");

    act(() => {
      vi.advanceTimersByTime(8000);
    });
    expect(result.current.status).toBe("stopped");
    expect(result.current.tasks).toHaveLength(2);
    expect(result.current.answer).toBeNull();
  });
});
