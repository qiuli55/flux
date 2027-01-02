// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "./client";

describe("api uploadAttachment and continueTask", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("uploads raw File bytes without JSON.stringify or application/json Content-Type", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      Response.json({
        success: true,
        code: "ok",
        message: "",
        data: { id: "att-1", name: "notes.txt", size: 5, path: "/tmp/notes.txt" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const file = new File(["hello"], "notes.txt", { type: "text/plain" });
    const uploaded = await api.uploadAttachment(file);

    expect(uploaded.id).toBe("att-1");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/uploads?name=notes.txt&mime=text%2Fplain");
    expect(init.method).toBe("POST");
    expect(init.body).toBe(file);
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("text/plain");
  });

  it("falls back to application/octet-stream when File has empty MIME type", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      Response.json({
        success: true,
        code: "ok",
        message: "",
        data: { id: "att-2", name: "raw.bin", size: 3, path: "/tmp/raw.bin" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const file = new File([new Uint8Array([1, 2, 3])], "raw.bin");
    await api.uploadAttachment(file);

    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.body).toBe(file);
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/octet-stream");
  });

  it("passes attachment_ids to continueTask", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      Response.json({
        success: true,
        code: "ok",
        message: "",
        data: { task: { id: "task-1" }, messages: [] },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.continueTask(
      "task-1",
      "continue please",
      undefined,
      { grantId: "na_grant", clientMessageId: "msg-1", selectionRevision: 3 },
      ["att-1", "att-2"],
    );

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/tasks/task-1/continue");
    expect(JSON.parse(String(init.body))).toEqual({
      content: "continue please",
      attachment_ids: ["att-1", "att-2"],
      model_source: "flux",
      grant_id: "na_grant",
      client_message_id: "msg-1",
      selection_revision: 3,
    });
  });
});
