// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "./client";

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

function mockHandoff(data: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ success: true, data }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("accepts a v2 handoff for the requested task", async () => {
  const data = {
    schema_version: 2,
    package: { schema_version: 2, task_id: "task-1", source_revision: "source-revision" },
    source_ref: "scoped-ref",
    preview: "用户确认的验收条件",
  };
  const fetch = mockHandoff(data);

  await expect(api.createTaskHandoff("task-1")).resolves.toEqual(data);
  expect(fetch).toHaveBeenCalledWith("/api/v1/tasks/task-1/handoff", expect.objectContaining({ method: "POST" }));
});

it("reports an upgrade when the handoff endpoint returns legacy data", async () => {
  mockHandoff({ summary: "前情摘要", from_task_id: "task-1" });

  await expect(api.createTaskHandoff("task-1")).rejects.toMatchObject({ code: "context_upgrade_required" });
});

it("refuses a reference for a different source task", async () => {
  mockHandoff({
    schema_version: 2,
    package: { schema_version: 2, task_id: "other-task", source_revision: "source-revision" },
    source_ref: "scoped-ref",
    preview: "另一个任务",
  });

  await expect(api.createTaskHandoff("task-1")).rejects.toMatchObject({ code: "invalid_context_handoff" });
});
