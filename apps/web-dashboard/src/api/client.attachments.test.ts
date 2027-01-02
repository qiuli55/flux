// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "./client";

beforeEach(() => localStorage.clear());
afterEach(() => vi.unstubAllGlobals());

function mockUpload(data: unknown) {
  const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ success: true, data })));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("uploads the original file body with the established query contract", async () => {
  const fetchMock = mockUpload({ id: "upload-1", name: "需求 说明.md", size: 3, mime: "text/markdown" });
  const file = new File(["abc"], "需求 说明.md", { type: "text/markdown" });

  await expect(api.uploadAttachment(file, file.name)).resolves.toMatchObject({ id: "upload-1" });

  const [url, options] = fetchMock.mock.calls[0]!;
  expect(url).toBe("/api/v1/uploads?name=%E9%9C%80%E6%B1%82%20%E8%AF%B4%E6%98%8E.md&mime=text%2Fmarkdown");
  expect(options.method).toBe("POST");
  expect(options.body).toBe(file);
  expect(options.headers["Content-Type"]).toBe("text/markdown");
});

it("keeps attachment and idempotency fields on every message path", async () => {
  const fetchMock = mockUpload({ messages: [] });

  await api.sendTaskMessage("task-1", "正文", ["upload-1"], "message-1");
  await api.continueTask("task-1", "续修", undefined, ["upload-2"], "message-2");
  await api.enqueueTaskMessage("task-1", "排队", "queue", "message-1", ["upload-3"]);

  expect(JSON.parse(fetchMock.mock.calls[0]![1]!.body)).toEqual({ content: "正文", attachment_ids: ["upload-1"], client_message_id: "message-1" });
  expect(JSON.parse(fetchMock.mock.calls[1]![1]!.body)).toEqual({ content: "续修", attachment_ids: ["upload-2"], client_message_id: "message-2" });
  expect(JSON.parse(fetchMock.mock.calls[2]![1]!.body)).toEqual({
    content: "排队", mode: "queue", client_message_id: "message-1", attachment_ids: ["upload-3"],
  });
});

it("keeps attachment and request ids when creating an ordinary conversation", async () => {
  const fetchMock = mockUpload({ id: "task-1" });

  await api.createTask({
    project_id: null,
    description: "",
    attachment_ids: ["upload-1"],
    client_request_id: "request-1",
    client_message_id: "request-1",
    start: true,
  });

  expect(JSON.parse(fetchMock.mock.calls[0]![1]!.body)).toEqual(expect.objectContaining({
    description: "",
    attachment_ids: ["upload-1"],
    client_request_id: "request-1",
    client_message_id: "request-1",
    start: true,
  }));
});
