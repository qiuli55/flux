// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

import { clearAuth, getAuth, setAuth } from "./auth";
import { api } from "./client";

describe("api uploadAttachment and continueTask", () => {
  const profile = (id: string) => ({
    accessToken: "access-" + id, refreshToken: "refresh-" + id,
    user: { id, username: id }, expiresAt: Date.now() + 600_000,
  });

  afterEach(() => {
    clearAuth();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("never replays an attachment under a different account after a late 401", async () => {
    setAuth(profile("original"));
    const second = profile("second");
    const send = vi.fn(async () => {
      setAuth(second);
      return Response.json({ success: false, message: "expired" }, { status: 401 });
    });
    vi.stubGlobal("fetch", send);
    await expect(api.uploadAttachment(new File(["sample"], "file.txt"))).rejects.toMatchObject({ status: 401 });
    expect(send).toHaveBeenCalledTimes(1);
    expect(getAuth()).toEqual(second);
  });

  it("retries the same file exactly once after a refresh for the same account", async () => {
    const owner = profile("original");
    setAuth(owner);
    const file = new File(["sample"], "file.txt");
    const send = vi.fn()
      .mockResolvedValueOnce(Response.json({ success: false }, { status: 401 }))
      .mockResolvedValueOnce(Response.json({ success: true, data: {
        access_token: "renewed", refresh_token: "next", user: owner.user,
      } }))
      .mockResolvedValueOnce(Response.json({ success: true, data: { id: "attachment" } }));
    vi.stubGlobal("fetch", send);
    await expect(api.uploadAttachment(file)).resolves.toMatchObject({ id: "attachment" });
    expect(send).toHaveBeenCalledTimes(3);
    expect(send.mock.calls[2]?.[1].body).toBe(file);
    expect(send.mock.calls[2]?.[1].headers.Authorization).toBe("Bearer renewed");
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
