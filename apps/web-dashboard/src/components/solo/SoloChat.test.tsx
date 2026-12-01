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
