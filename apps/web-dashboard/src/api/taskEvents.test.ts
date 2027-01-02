// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearAuth, setAuth } from "./auth";
import { streamTaskEvents, type TaskStreamEvent } from "./taskEvents";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function jsonResponse(payload: unknown) {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
}

describe("streamTaskEvents", () => {
  it("SSE 不可用时退化为 /events 轮询，并按 seq 续传", async () => {
    const events: TaskStreamEvent[] = [
      { seq: 1, type: "assistant_start", data: {} },
      { seq: 2, type: "assistant_delta", data: { text: "你好" } },
    ];
    const seen: string[] = [];
    const urls: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      urls.push(url);
      if (url.includes("/stream")) {
        return new Response("", { status: 404, headers: { "content-type": "application/json" } });
      }
      const after = Number(new URL(url, "http://x").searchParams.get("after_seq") ?? 0);
      return jsonResponse({ data: events.filter((event) => event.seq > after) });
    });
    vi.stubGlobal("fetch", fetchMock);

    const controller = new AbortController();
    const run = streamTaskEvents("task-1", controller.signal, (type, event) => {
      seen.push(`${type}:${event?.seq ?? 0}`);
      if (seen.length === events.length) controller.abort();
    });
    await run;

    expect(urls[0]).toContain("/tasks/task-1/stream");
    expect(urls.some((url) => url.includes("/tasks/task-1/events?after_seq=0"))).toBe(true);
    expect(seen).toEqual(["assistant_start:1", "assistant_delta:2"]);
  });

  it("断线重连按 after_seq 续传，不重放整段缓冲", async () => {
    const urls: string[] = [];
    const events: TaskStreamEvent[] = [
      { seq: 1, type: "assistant_start", data: {} },
      { seq: 2, type: "assistant_delta", data: { text: "旧" } },
      { seq: 3, type: "assistant_delta", data: { text: "新" } },
    ];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      urls.push(url);
      if (url.includes("/stream")) {
        return new Response("", { status: 503, headers: { "content-type": "text/plain" } });
      }
      const after = Number(new URL(url, "http://x").searchParams.get("after_seq") ?? 0);
      return jsonResponse({ data: events.filter((event) => event.seq > after) });
    }));

    const controller = new AbortController();
    const seen: number[] = [];
    await streamTaskEvents(
      "task-3",
      controller.signal,
      (_type, event) => {
        seen.push(event?.seq ?? 0);
        if (seen.length === 1) controller.abort();
      },
      2,
    );

    expect(urls[0]).toContain("after_seq=2");
    expect(urls.some((url) => url.includes("/events?after_seq=2"))).toBe(true);
    expect(seen).toEqual([3]);
  });

  it("SSE 正常时按帧回调类型与整帧数据", async () => {
    const frames = [
      `id: 1\nevent: task.event\ndata: ${JSON.stringify({ seq: 1, type: "run_event", data: { kind: "text", text: "hi" } })}\n\n`,
    ].join("");
    vi.stubGlobal("fetch", vi.fn(async () => {
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(new TextEncoder().encode(frames));
          controller.close();
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "content-type": "text/event-stream" },
      });
    }));

    const received: Array<[string, TaskStreamEvent | undefined]> = [];
    await streamTaskEvents("task-2", new AbortController().signal, (type, event) => {
      received.push([type, event]);
    });

    expect(received).toHaveLength(1);
    expect(received[0]?.[0]).toBe("run_event");
    expect(received[0]?.[1]?.data).toEqual({ kind: "text", text: "hi" });
  });
});

it.each([401, 404, 200])("does not reconnect or forward a frame under a new account after SSE returns %i", async (status) => {
  const signIn = (id: string) => setAuth({
    accessToken: id, refreshToken: "session-" + id, user: { id, username: id }, expiresAt: Date.now() + 60_000,
  });
  const controller = new AbortController();
  signIn("original");
  const send = vi.fn(async () => {
    signIn("other");
    return new Response('data: {"type":"assistant_delta","seq":1,"data":{}}\n\n', {
      status, headers: { "content-type": "text/event-stream" },
    });
  });
  vi.stubGlobal("fetch", send);
  const onEvent = vi.fn();
  const timeout = setTimeout(() => controller.abort(), 1000);
  try {
    await streamTaskEvents("original-task", controller.signal, onEvent);
    expect(send).toHaveBeenCalledTimes(1);
    expect(onEvent).not.toHaveBeenCalled();
  } finally {
    clearTimeout(timeout);
    clearAuth();
  }
});
