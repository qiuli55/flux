// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react";
import { afterEach, beforeAll, expect, it } from "vitest";

import type { TaskMessage } from "../../api/types";
import { SoloChat } from "./SoloChat";

beforeAll(() => {
  // jsdom 没有实现滚动与 ResizeObserver；聊天面板的布局副作用在测试里直接跳过。
  Object.defineProperty(Element.prototype, "scrollTo", { value: () => undefined, writable: true });
  if (typeof window.ResizeObserver === "undefined") {
    class NoopResizeObserver {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    (window as unknown as { ResizeObserver: typeof NoopResizeObserver }).ResizeObserver =
      NoopResizeObserver;
  }
});

afterEach(() => {
  cleanup();
});

function message(overrides: Partial<TaskMessage>): TaskMessage {
  return {
    id: "m-1",
    task_id: "t-1",
    seq: 1,
    role: "assistant",
    kind: "text",
    content: "",
    payload: null,
    created_at: "2026-01-01T00:00:00",
    ...overrides,
  };
}

function renderChat(messages: TaskMessage[]) {
  return render(
    <SoloChat
      taskId="t-1"
      messages={messages}
      hasMore={false}
      loading={false}
      loadingOlder={false}
      error={null}
      sending={false}
      sendingHint=""
      onLoadOlder={() => undefined}
      onCopy={() => undefined}
      onQuote={() => undefined}
    />,
  );
}

it("截图消息在会话里渲染真实 data_url 图片，而不是只有文字", () => {
  const dataUrl = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg==";
  const { container } = renderChat([
    message({
      kind: "screenshot",
      content: "已截取分享范围：主屏",
      payload: {
        data_url: dataUrl,
        width: 1280,
        height: 720,
        source: "desktop-share",
        label: "主屏",
      },
    }),
  ]);

  const image = container.querySelector<HTMLImageElement>("img.msg-shot-img");
  expect(image).toBeTruthy();
  expect(image?.getAttribute("src")).toBe(dataUrl);
  expect(image?.getAttribute("alt")).toContain("已截取分享范围");
  expect(container.textContent).toContain("1280 × 720");
  expect(container.textContent).toContain("主屏");
});

it("普通文字消息不会生成图片节点", () => {
  const { container } = renderChat([
    message({ kind: "text", content: "普通回复", payload: null }),
  ]);
  expect(container.querySelector("img.msg-shot-img")).toBeNull();
});

it("工作流排在最终答复之前，且不重复渲染同一段正文", async () => {
  const { TaskStreamStore } = await import("../stream/streamModel");
  const store = new TaskStreamStore(() => 1_000);
  store.apply({ seq: 1, type: "run_event", data: { kind: "thinking", text: "先看目录。" } });
  store.apply({
    seq: 2,
    type: "run_event",
    data: { kind: "tool", call_id: "c1", name: "bash", detail: "ls src", category: "command", status: "completed" },
  });
  store.apply({ seq: 3, type: "run_event", data: { kind: "text", text: "改好了，测试全绿。" } });
  store.flush();
  store.apply({
    seq: 4,
    type: "run_finished",
    data: { status: "completed", message: { id: "reply-1", kind: "text", content: "改好了，测试全绿。" } },
  });

  const { container } = render(
    <SoloChat
      taskId="t-1"
      messages={[
        message({ id: "u-1", seq: 1, role: "user", kind: "text", content: "改一下" }),
        message({ id: "reply-1", seq: 2, role: "assistant", kind: "text", content: "改好了，测试全绿。" }),
      ]}
      hasMore={false}
      loading={false}
      loadingOlder={false}
      error={null}
      sending={false}
      sendingHint=""
      stream={store.getSnapshot()}
      onLoadOlder={() => undefined}
      onCopy={() => undefined}
      onQuote={() => undefined}
    />,
  );

  const html = container.innerHTML;
  const workflowAt = html.indexOf("stx-wf");
  const replyAt = html.indexOf("改好了，测试全绿。");
  expect(workflowAt).toBeGreaterThan(-1);
  expect(replyAt).toBeGreaterThan(workflowAt);
  // 时间线里的重复正文被摘掉，只留落库那一条
  expect(html.split("改好了，测试全绿。").length - 1).toBe(1);
  expect(container.textContent).toContain("先看目录。");
  // 状态行固定在聊天底部（输入区上方），不重复渲染在时间线里
  const statusLines = container.querySelectorAll(".chat-wrap > .stx-status");
  expect(statusLines.length).toBe(1);
  expect(container.querySelectorAll(".stx-wf .stx-status").length).toBe(0);
});
