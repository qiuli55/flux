// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";

import { TaskStreamStore, dedupeStreamText, formatElapsed, formatStepDuration } from "./streamModel";
import type { TaskStreamEvent } from "../../api/taskEvents";

let seq = 0;

function event(type: string, data: Record<string, unknown> = {}): TaskStreamEvent {
  seq += 1;
  return { seq, type, data };
}

afterEach(() => {
  seq = 0;
});

describe("TaskStreamStore", () => {
  it("增量先到、run_started 后到时不重置阶段与计时", () => {
    const store = new TaskStreamStore(() => 1_000);
    store.apply(event("run_event", { kind: "text", text: "先到的正文" }));
    store.flush();
    const before = store.getSnapshot();
    store.apply(event("run_started", { run_id: "run-1" }));
    const after = store.getSnapshot();
    expect(after.stages).toHaveLength(1);
    expect(after.stages[0]).toMatchObject({ text: "先到的正文" });
    expect(after.startedAt).toBe(before.startedAt);
    expect(after.runId).toBe("run-1");
  });

  it("思考增量按帧合并成一段，正文到达时先落定思考", () => {
    const store = new TaskStreamStore(() => 1_000);
    store.apply(event("run_event", { kind: "thinking", text: "先看目录，" }));
    store.apply(event("run_event", { kind: "thinking", text: "再改文件。" }));
    store.flush();
    let snapshot = store.getSnapshot();
    expect(snapshot.stages).toHaveLength(1);
    expect(snapshot.stages[0]).toMatchObject({ type: "thought", text: "先看目录，再改文件。" });

    store.apply(event("run_event", { kind: "text", text: "改好了。" }));
    store.flush();
    snapshot = store.getSnapshot();
    expect(snapshot.stages.map((stage) => stage.type)).toEqual(["thought", "text"]);
    expect(snapshot.stages[0]).toMatchObject({ active: false });
    expect(snapshot.live).toBe(true);
  });

  it("同一 call_id 的 stdout 增量合并到同一步，收尾后状态与用时落定", () => {
    const store = new TaskStreamStore(() => 5_000);
    store.apply(
      event("run_event", {
        kind: "tool",
        call_id: "call-1",
        name: "bash",
        detail: "npm test",
        category: "command",
        status: "running",
      }),
    );
    store.apply(
      event("run_event", {
        kind: "tool",
        call_id: "call-1",
        output: "RUN v3\n",
        status: "running",
      }),
    );
    store.apply(
      event("run_event", {
        kind: "tool",
        call_id: "call-1",
        output: "✓ 3 passed\n",
        status: "running",
      }),
    );
    let snapshot = store.getSnapshot();
    expect(snapshot.stages).toHaveLength(1);
    const running = snapshot.stages[0];
    expect(running?.type).toBe("tool");
    if (running?.type !== "tool") throw new Error("expected tool stage");
    expect(running.step.output).toBe("RUN v3\n✓ 3 passed\n");
    expect(running.step.status).toBe("running");

    store.apply(
      event("run_event", {
        kind: "tool",
        call_id: "call-1",
        output: "Tests  3 passed (3)\n",
        status: "completed",
      }),
    );
    snapshot = store.getSnapshot();
    const done = snapshot.stages[0];
    if (done?.type !== "tool") throw new Error("expected tool stage");
    // 收尾快照带了完整输出：直接替换，不重复拼接
    expect(done.step.output).toBe("Tests  3 passed (3)\n");
    expect(done.step.status).toBe("done");
    expect(done.endedAt).not.toBeNull();
  });

  it("没有 call_id 的收尾事件按最近一个同名运行中步骤兜底合并", () => {
    const store = new TaskStreamStore(() => 2_000);
    store.apply(event("run_event", { kind: "tool", name: "read", detail: "src/a.ts", status: "running" }));
    store.apply(event("run_event", { kind: "tool", name: "read", output: "1 export {}", status: "completed" }));
    const snapshot = store.getSnapshot();
    expect(snapshot.stages).toHaveLength(1);
    const stage = snapshot.stages[0];
    if (stage?.type !== "tool") throw new Error("expected tool stage");
    expect(stage.step.output).toBe("1 export {}");
    expect(stage.step.status).toBe("done");
  });

  it("重复 seq 与落定后的迟到增量都被忽略", () => {
    const store = new TaskStreamStore(() => 3_000);
    store.apply({ seq: 7, type: "run_event", data: { kind: "text", text: "一" } });
    store.flush();
    store.apply({ seq: 7, type: "run_event", data: { kind: "text", text: "一" } });
    store.flush();
    expect(store.getSnapshot().stages[0]).toMatchObject({ text: "一" });
    expect(store.getSnapshot().stages).toHaveLength(1);
  });

  it("Run 终态收起运行中的步骤并保留最终答复的消息 id", () => {
    const store = new TaskStreamStore(() => 4_000);
    store.apply(event("run_event", { kind: "tool", call_id: "c", name: "bash", status: "running" }));
    store.apply(
      event("run_finished", {
        status: "completed",
        message: { id: "msg-9", kind: "run_finished", content: "完成" },
      }),
    );
    const snapshot = store.getSnapshot();
    expect(snapshot.live).toBe(false);
    expect(snapshot.resultMessageId).toBe("msg-9");
    const stage = snapshot.stages[0];
    if (stage?.type !== "tool") throw new Error("expected tool stage");
    expect(stage.step.status).toBe("done");
  });

  it("run_status 先收尾、run_finished 后到：仍补上结果消息 id", () => {
    const store = new TaskStreamStore(() => 4_000);
    store.apply(event("run_event", { kind: "text", text: "完成" }));
    store.apply(event("run_status", { status: "completed" }));
    expect(store.getSnapshot().live).toBe(false);
    store.apply(
      event("run_finished", {
        status: "completed",
        message: { id: "msg-1", kind: "text", content: "完成" },
      }),
    );
    expect(store.getSnapshot().resultMessageId).toBe("msg-1");
    expect(store.getSnapshot().stages).toHaveLength(1);
  });

  it("失败终态把运行中的步骤标成失败并给出错误", () => {
    const store = new TaskStreamStore(() => 4_000);
    store.apply(event("run_event", { kind: "tool", call_id: "c", name: "bash", status: "running" }));
    store.apply(event("run_status", { status: "failed", error: "命令超时" }));
    const snapshot = store.getSnapshot();
    expect(snapshot.error).toBe("命令超时");
    const stage = snapshot.stages[0];
    if (stage?.type !== "tool") throw new Error("expected tool stage");
    expect(stage.step.status).toBe("failed");
  });

  it("手动停止保留已生成内容并把运行中的步骤标成已停止", () => {
    const store = new TaskStreamStore(() => 6_000);
    store.apply(event("run_event", { kind: "thinking", text: "想一想" }));
    store.apply(event("run_event", { kind: "tool", call_id: "c", name: "bash", status: "running" }));
    store.markStopped();
    const snapshot = store.getSnapshot();
    expect(snapshot.live).toBe(false);
    expect(snapshot.stopped).toBe(true);
    expect(snapshot.stages).toHaveLength(2);
    const tool = snapshot.stages[1];
    if (tool?.type !== "tool") throw new Error("expected tool stage");
    expect(tool.step.status).toBe("stopped");
  });

  it("切换任务时清空过程并把 seq 水位归零", () => {
    const store = new TaskStreamStore(() => 7_000);
    store.apply({ seq: 42, type: "run_event", data: { kind: "text", text: "旧任务" } });
    store.flush();
    expect(store.getSnapshot().stages).toHaveLength(1);
    store.resetTask();
    expect(store.getSnapshot().stages).toHaveLength(0);
    store.apply({ seq: 1, type: "run_event", data: { kind: "text", text: "新任务" } });
    store.flush();
    expect(store.getSnapshot().stages[0]).toMatchObject({ text: "新任务" });
  });
});

describe("dedupeStreamText", () => {
  it("落库正文与流式尾部一致时摘掉重复的正文段", () => {
    const store = new TaskStreamStore(() => 1_000);
    store.apply(event("run_event", { kind: "text", text: "已经完成，测试全绿。" }));
    store.flush();
    const deduped = dedupeStreamText(store.getSnapshot(), "已经完成，测试全绿。");
    expect(deduped.stages).toHaveLength(0);
  });

  it("长回答只保留尾部时也能识别为同一段话", () => {
    const tail = "x".repeat(200);
    const store = new TaskStreamStore(() => 1_000);
    store.apply(event("run_event", { kind: "text", text: tail }));
    store.flush();
    expect(dedupeStreamText(store.getSnapshot(), `开头${tail}`).stages).toHaveLength(0);
  });

  it("正文不同（短句）时不误删", () => {
    const store = new TaskStreamStore(() => 1_000);
    store.apply(event("run_event", { kind: "text", text: "好的" }));
    store.flush();
    expect(dedupeStreamText(store.getSnapshot(), "好的，我继续处理后面的步骤").stages).toHaveLength(1);
  });
});

describe("用时格式化", () => {
  it("步骤用时保留一位小数", () => {
    expect(formatStepDuration(0)).toBe("0.0s");
    expect(formatStepDuration(1_250)).toBe("1.3s");
  });

  it("整轮用时按分/小时进位", () => {
    expect(formatElapsed(9_000)).toBe("9s");
    expect(formatElapsed(65_000)).toBe("1m 05s");
    expect(formatElapsed(3_725_000)).toBe("1h 02m");
  });
});
