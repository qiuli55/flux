// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";

import { api } from "./client";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function mockFetch(data: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ success: true, data }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("sends the selected thinking level on task creation", async () => {
  const fetchMock = mockFetch({ id: "task-1", thinking_level: "high" });
  await api.createTask({
    description: "高思考档位",
    project_id: null,
    thinking_level: "high",
    start: false,
  });
  const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(JSON.parse(String(init.body))).toMatchObject({ thinking_level: "high" });
});

it("sends the selected thinking level on a DSH run", async () => {
  const fetchMock = mockFetch({ run_id: "run-1", thinking_level: "high" });
  await api.startDshRun("想一想", undefined, null, undefined, null, "normal", "high");
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/dsh/runs");
  expect(JSON.parse(String(init.body))).toMatchObject({ thinking_level: "high" });
});

it("posts thinking-level changes and queries the capability endpoint", async () => {
  const fetchMock = mockFetch({ id: "task-1", thinking_level: "medium" });
  await api.setThinkingLevel("task-1", "medium");
  let [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/tasks/task-1/thinking-level");
  expect(JSON.parse(String(init.body))).toEqual({ level: "medium" });

  fetchMock.mockResolvedValue(
    Response.json({ success: true, data: { runtime: "dsh", supported: false } }),
  );
  await api.getThinkingCapability("dsh", "deepseek-chat");
  [url] = fetchMock.mock.calls[1] as [string, RequestInit];
  expect(url).toBe("/api/v1/agent-runtime/thinking?runtime=dsh&model=deepseek-chat");
});
