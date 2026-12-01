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

it("loads per-agent capabilities from the dedicated endpoint", async () => {
  const fetchMock = mockFetch([{ agent: "dsh", pop_choices: true }]);
  const rows = await api.listAgentCapabilities();
  expect(rows[0]!.agent).toBe("dsh");
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/agent-capabilities");
  expect(init.method).toBe("GET");
});

it("updates one agent without sending a global switch", async () => {
  const fetchMock = mockFetch({ agent: "codex", report_progress: true });
  await api.updateAgentCapability("codex", { report_progress: true });
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/agent-capabilities/codex");
  expect(init.method).toBe("PUT");
  expect(JSON.parse(String(init.body))).toEqual({ report_progress: true });
});

it("creates an automation with an explicit permission mode", async () => {
  const fetchMock = mockFetch({ id: "auto-1", permission_mode: "normal" });
  await api.createAutomation({
    name: "每日检查",
    agent: "dsh",
    prompt: "检查依赖",
    working_directory: "",
    trigger: "scheduled",
    enabled: true,
    schedule: { kind: "weekdays", time: "09:30" },
    timezone: "Asia/Shanghai",
    permission_mode: "normal",
  });
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/automations");
  expect(init.method).toBe("POST");
  expect(JSON.parse(String(init.body))).toMatchObject({
    name: "每日检查",
    trigger: "scheduled",
    timezone: "Asia/Shanghai",
    permission_mode: "normal",
  });
});

it("runs an automation through its run endpoint", async () => {
  const fetchMock = mockFetch({ id: "run-1", status: "running", task_id: "task-1" });
  const run = await api.runAutomation("auto-1");
  expect(run.task_id).toBe("task-1");
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/automations/auto-1/run");
  expect(init.method).toBe("POST");
});

it("lists the read-only file library with filters and has no write helpers", async () => {
  const fetchMock = mockFetch([]);
  await api.listFileLibrary({ type: "pdf", source: "user_upload" });
  const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  expect(url).toBe("/api/v1/file-library?type=pdf&source=user_upload");
  expect(init.method).toBe("GET");
  const callable = api as unknown as Record<string, unknown>;
  expect(callable.deleteFileLibrary).toBeUndefined();
  expect(callable.renameFileLibrary).toBeUndefined();
});
