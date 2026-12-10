// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { StreamTimeline } from "./StreamTimeline";
import { TaskStreamStore, ensureRunningSnapshot } from "./streamModel";

afterEach(() => {
  cleanup();
});

function snapshotFrom(build: (store: TaskStreamStore) => void) {
  const store = new TaskStreamStore(() => 1_000);
  build(store);
  store.flush();
  return store.getSnapshot();
}

describe("StreamTimeline", () => {
  it("思考 / 命令 / 正文排在同一条工作流里，命令行带状态与输出", () => {
    const snapshot = snapshotFrom((store) => {
      store.apply({ seq: 1, type: "run_event", data: { kind: "thinking", text: "先看目录。" } });
      store.apply({
        seq: 2,
        type: "run_event",
        data: { kind: "tool", call_id: "c1", name: "bash", detail: "ls src", category: "command", status: "running" },
      });
      store.apply({ seq: 3, type: "run_event", data: { kind: "tool", call_id: "c1", output: "a.ts\nb.ts", status: "completed" } });
      store.apply({ seq: 4, type: "run_event", data: { kind: "text", text: "目录里有两个文件。" } });
    });
    render(<StreamTimeline snapshot={snapshot} onStop={() => undefined} />);

    expect(screen.getByText("先看目录。")).toBeTruthy();
    expect(screen.getByText("$ ls src")).toBeTruthy();
    expect(screen.getByLabelText("完成")).toBeTruthy();
    expect(screen.getByText("b.ts")).toBeTruthy();
    expect(screen.getByText("目录里有两个文件。")).toBeTruthy();
    expect(screen.getByText("Working…")).toBeTruthy();
    expect(screen.getByText("停止")).toBeTruthy();
  });

  it("结束后状态行显示完成与总用时，不再出现 Working", () => {
    const store = new TaskStreamStore(() => 1_000);
    store.apply({ seq: 1, type: "run_event", data: { kind: "text", text: "好了。" } });
    store.flush();
    store.apply({ seq: 2, type: "run_finished", data: { status: "completed" } });
    render(<StreamTimeline snapshot={store.getSnapshot()} />);

    expect(screen.queryByText("Working…")).toBeNull();
    expect(screen.getByText("完成")).toBeTruthy();
  });

  it("失败步骤显示 ✗ 并给出错误行", () => {
    const snapshot = snapshotFrom((store) => {
      store.apply({
        seq: 1,
        type: "run_event",
        data: { kind: "tool", call_id: "c1", name: "bash", detail: "pytest", category: "command", status: "failed" },
      });
      store.apply({ seq: 2, type: "run_event", data: { kind: "error", text: "2 failed" } });
    });
    render(<StreamTimeline snapshot={snapshot} />);

    expect(screen.getByLabelText("失败")).toBeTruthy();
    expect(screen.getByText("2 failed")).toBeTruthy();
  });

  it("任务在执行但还没有增量时只显示 Working 状态行", () => {
    const snapshot = ensureRunningSnapshot(new TaskStreamStore(() => 1_000).getSnapshot(), true);
    render(<StreamTimeline snapshot={snapshot} onStop={() => undefined} />);
    expect(screen.getByText("Working…")).toBeTruthy();
    expect(screen.getByText("停止")).toBeTruthy();
  });

  it("没有过程也没有运行时什么都不渲染", () => {
    const snapshot = snapshotFrom(() => undefined);
    const { container } = render(<StreamTimeline snapshot={snapshot} />);
    expect(container.firstChild).toBeNull();
  });
});
