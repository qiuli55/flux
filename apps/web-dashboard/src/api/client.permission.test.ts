// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { api } from "./client";

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function mockFetch(data: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ success: true, data }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("posts permission-mode changes to the existing task endpoint", async () => {
  const fetchMock = mockFetch({ id: "task-1", permission_mode: "plan" });
  const task = await api.setPermissionMode("task-1", "plan");

  expect(task.permission_mode).toBe("plan");
  expect(fetchMock).toHaveBeenCalledOnce();
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/tasks/task-1/permission-mode");
  expect(init.method).toBe("POST");
  expect(JSON.parse(String(init.body))).toEqual({ mode: "plan" });
});

it("sends the initial permission mode when creating a task", async () => {
  const fetchMock = mockFetch({ id: "task-2", permission_mode: "full" });
  await api.createTask({
    description: "新对话",
    project_id: null,
    permission_mode: "full",
    start: false,
  });
  const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(JSON.parse(String(init.body))).toMatchObject({
    description: "新对话",
    permission_mode: "full",
  });
});

it("sends the permission mode for a direct DSH run", async () => {
  const fetchMock = mockFetch({ run_id: "run-1", permission_mode: "plan" });
  await api.startDshRun("只出计划", undefined, null, undefined, null, "plan");
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/dsh/runs");
  expect(JSON.parse(String(init.body))).toMatchObject({
    instruction: "只出计划",
    permission_mode: "plan",
  });
});
