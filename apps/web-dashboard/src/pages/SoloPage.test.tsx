// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi, type Mock } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { ApiError, api } from "../api/client";
import type { Change, Project, Task, TaskMessage } from "../api/types";
import { queueSoloIntent } from "../app/soloIntent";
import { useDesktopWorkspace } from "../app/DesktopWorkspace";
import { SoloPage } from "./SoloPage";

vi.mock("../api/client", async () => {
  class ApiError extends Error {
    readonly code: string;
    readonly status: number;
    constructor(message: string, code: string, status: number) {
      super(message);
      this.code = code;
      this.status = status;
    }
  }
  const api = new Proxy({}, {
    get: (target, property: string) => {
      if (!(property in target)) (target as Record<string, unknown>)[property] = vi.fn();
      return (target as Record<string, unknown>)[property];
    },
  });
  return { ApiError, api };
});
vi.mock("../api/taskEvents", () => ({ streamTaskEvents: vi.fn(() => new Promise<void>(() => undefined)) }));
vi.mock("../app/toast", () => ({ toast: vi.fn() }));
vi.mock("../app/DesktopWorkspace", () => ({ useDesktopWorkspace: vi.fn(() => null) }));

const project: Project = {
  id: "project-1", name: "测试项目", repository: null, metadata: {}, created_at: null, updated_at: null,
};

function task(id: string, description: string, status: Task["status"] = "pending"): Task {
  return {
    id, description, status, priority: 0, agent_id: null, project_id: project.id,
    result: null, created_at: "2026-12-21T00:00:00Z", decision_mode: "auto",
    permission_mode: "normal", confirmation: null, decisions: [], pending_decision: null, run_id: null,
  };
}

function message(id: string, taskId: string, content: string): TaskMessage {
  return { id, task_id: taskId, seq: 1, role: "user", kind: "text", content, payload: null, created_at: "2026-12-21T00:00:00Z" };
}

function failedChange(taskId: string): Change {
  return {
    id: "change-1", project_id: project.id, task_id: taskId, group_id: null,
    file_path: "src/example.ts", kind: "modify", original_hash: "before",
    original_content: "before", proposed_content: "after", diff: "-before\n+after",
    added_lines: 1, removed_lines: 1, hunks: 1, reason: null, summary: null,
    agent_source: null, status: "failed", backup_path: null, apply_error: null,
    verification: { batch_id: "batch-1", status: "failed", rollback: "restored" },
    rejection_reason: null, expires_at: null, expired_reason: null, recovery_resolution: null,
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

function renderPage(initialEntry = "/") {
  return render(<MemoryRouter initialEntries={[initialEntry]}><SoloPage navigate={() => undefined} onOpenWorkspace={() => undefined} /></MemoryRouter>);
}

function compose(text: string) {
  const input = screen.getByRole("textbox", { name: "任务需求或补充说明" });
  fireEvent.change(input, { target: { value: text } });
  return input;
}

async function clickSend() {
  const button = await screen.findByRole("button", { name: /^发送$/ });
  fireEvent.click(button);
}

beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(useDesktopWorkspace).mockReturnValue(null);
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: false, media: query, onchange: null,
    addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
  }));
  const mocked = api as unknown as Record<string, Mock | undefined>;
  const mock = (name: string): Mock => mocked[name]!;
  for (const name of [
    "listAgents", "listInstallations", "listChanges", "listTeamJobs", "listTeamMessages",
    "scanCapabilities", "listCapabilities",
  ]) mock(name).mockResolvedValue([]);
  mock("listProjects").mockResolvedValue([project]);
  mock("listTasks").mockResolvedValue([]);
  mock("getTask").mockImplementation(async (id: string) => task(id, "定位任务"));
  mock("listTaskMessages").mockResolvedValue({ items: [], hasMore: false });
  mock("getTaskQueue").mockResolvedValue({ supported: false, items: [] });
  mock("getAssistantSettings").mockResolvedValue({ preferences: { running_message_strategy: "queue" } });
  mock("getThinkingCapability").mockResolvedValue({ supported: false, levels: [], default: "none", reason: "", native: {} });
  mock("dshStatus").mockResolvedValue({ enabled: true });
  mock("uploadAttachment").mockImplementation(async (file: Blob, name: string) => ({ id: `upload-${name}`, name, size: file.size, mime: file.type }));
  mock("sendTaskMessage").mockImplementation(async (taskId: string, content: string) => ({
    task: task(taskId, content, "running"), messages: [message(`message-${content}`, taskId, content)],
  }));
});

afterEach(() => {
  cleanup();
  // Proxy-backed API methods are created lazily. Restoring a fresh mock here
  // would remove its queued default response while a later test is rendering.
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

Object.defineProperty(Element.prototype, "scrollTo", { value: vi.fn(), writable: true });
if (typeof window.ResizeObserver === "undefined") {
  class NoopResizeObserver { observe() {} unobserve() {} disconnect() {} }
  vi.stubGlobal("ResizeObserver", NoopResizeObserver);
}

it("creates an ordinary conversation once and sends subsequent messages with stable request ids", async () => {
  const created = task("created-1", "第一条");
  vi.mocked(api.listTasks).mockResolvedValue([]);
  vi.mocked(api.createTask).mockResolvedValue(created);
  vi.mocked(api.sendTaskMessage).mockImplementation(async (taskId: string, content: string) => ({
    task: task(taskId, content, "completed"),
    messages: [message(`message-${content}`, taskId, content)],
  }));
  renderPage();
  await screen.findByRole("heading", { name: "新建对话" });
  await waitFor(() => expect(vi.mocked(api.listProjects)).toHaveBeenCalled());

  compose("第一条");
  await clickSend();
  await waitFor(() => expect(vi.mocked(api.createTask)).toHaveBeenCalledTimes(1));
  expect(vi.mocked(api.createTask)).toHaveBeenCalledWith(expect.objectContaining({
    description: "第一条",
    client_request_id: expect.any(String), client_message_id: expect.any(String),
  }));
  await screen.findByRole("heading", { name: "第一条" });
  compose("第二条");
  await clickSend();
  await waitFor(() => expect(vi.mocked(api.sendTaskMessage)).toHaveBeenCalledWith(
    "created-1", "第二条", [], expect.any(String),
  ));
  await waitFor(() => expect(screen.getAllByText("Agent 已结束").length).toBeGreaterThan(0));
  expect(vi.mocked(api.createTask)).toHaveBeenCalledTimes(1);
  compose("第三条");
  await waitFor(() => expect((screen.getByRole("button", { name: "发送" }) as HTMLButtonElement).disabled).toBe(false));
  await clickSend();
  await waitFor(() => expect(vi.mocked(api.sendTaskMessage)).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.sendTaskMessage).mock.calls.map((call) => call[1])).toEqual(["第二条", "第三条"]);
});

it("Ctrl+N opens a blank ordinary conversation without the Bot factory", async () => {
  vi.mocked(api.listTasks).mockResolvedValue([]);
  renderPage();
  compose("保留这份草稿");
  fireEvent.keyDown(window, { key: "n", ctrlKey: true });
  queueSoloIntent("new-task");
  await waitFor(() => expect((screen.getByRole("textbox", { name: "任务需求或补充说明" }) as HTMLTextAreaElement).value).toBe(""));
  expect(screen.queryByRole("dialog", { name: /创建 Bot/ })).toBeNull();
  expect(vi.mocked(api.createTask)).not.toHaveBeenCalled();
});

it("offers Bot follow-up from the existing task details without creating a Bot", async () => {
  const existing = task("task-1", "已有任务");
  vi.mocked(api.listTasks).mockResolvedValue([existing]);
  vi.mocked(api.listBotLinkTargets).mockResolvedValue([]);
  renderPage();
  await screen.findByRole("heading", { name: "已有任务" });
  fireEvent.click(document.querySelector("summary")!);
  fireEvent.click(screen.getByRole("button", { name: "让 Bot 跟进" }));
  expect(await screen.findByRole("dialog", { name: "让 Bot 跟进" })).toBeTruthy();
  expect(await screen.findByText("当前没有已验证的 Bot 连接。请先完成账号和单台设备配对，再回来分享。")).toBeTruthy();
  expect(vi.mocked(api.createTask)).not.toHaveBeenCalled();
});

it("replays the same create id after an unknown failure and recovers the text", async () => {
  vi.mocked(api.listTasks).mockResolvedValue([]);
  vi.mocked(api.createTask)
    .mockRejectedValueOnce(new ApiError("连接中断", "network_error", 0))
    .mockResolvedValueOnce(task("created-1", "需要重试"));
  renderPage();
  await screen.findByRole("heading", { name: "新建对话" });
  compose("需要重试");
  await clickSend();
  await screen.findByDisplayValue("需要重试");
  const firstId = vi.mocked(api.createTask).mock.calls[0]![0].client_message_id;
  await clickSend();
  await waitFor(() => expect(vi.mocked(api.createTask)).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.createTask).mock.calls[1]![0]).toEqual(expect.objectContaining({
    client_request_id: firstId, client_message_id: firstId,
  }));
});

it("replays a failed ordinary send with its original message id", async () => {
  const existing = task("task-1", "已有对话");
  vi.mocked(api.listTasks).mockResolvedValue([existing]);
  vi.mocked(api.sendTaskMessage)
    .mockRejectedValueOnce(new ApiError("连接中断", "network_error", 0))
    .mockResolvedValueOnce({ task: existing, messages: [message("message-1", existing.id, "继续")] });
  renderPage();
  await screen.findByRole("heading", { name: "已有对话" });
  compose("继续");
  await clickSend();
  await screen.findByDisplayValue("继续");
  const firstId = vi.mocked(api.sendTaskMessage).mock.calls[0]![3];
  await clickSend();
  await waitFor(() => expect(vi.mocked(api.sendTaskMessage)).toHaveBeenCalledTimes(2));
  expect(vi.mocked(api.sendTaskMessage).mock.calls[1]![3]).toBe(firstId);
});

it("sends attachment-only drafts without inventing a text-only send", async () => {
  const existing = task("task-1", "已有对话");
  vi.mocked(api.listTasks).mockResolvedValue([existing]);
  renderPage();
  await screen.findByRole("heading", { name: "已有对话" });
  fireEvent.change(screen.getByLabelText("选择附件"), {
    target: { files: [new File(["fixture"], "evidence.txt", { type: "text/plain" })] },
  });
  await screen.findByText("evidence.txt");
  await clickSend();
  await waitFor(() => expect(vi.mocked(api.sendTaskMessage)).toHaveBeenCalledWith(
    "task-1", "", ["upload-evidence.txt"], expect.any(String),
  ));
});

it.each(["desktop", "web"])("routes the %s composer to send, queue or stop as the draft changes", async (surface) => {
  const existing = task("active-task", "继续工作", "pending");
  if (surface === "desktop") {
    vi.mocked(useDesktopWorkspace).mockReturnValue({
      taskId: existing.id, projectId: project.id, initializeProject: vi.fn(),
    } as unknown as ReturnType<typeof useDesktopWorkspace>);
  }
  const stopped = deferred<Task>();
  // Desktop also fetches the current task in the background. Reflect the
  // accepted send and cancellation there, just like the task endpoint.
  let snapshot = existing;
  vi.mocked(api.listTasks).mockResolvedValue([existing]);
  vi.mocked(api.getTask).mockImplementation(async () => snapshot);
  vi.mocked(api.sendTaskMessage).mockImplementationOnce(async (id, content) => {
    snapshot = { ...existing, status: "running" };
    return { task: snapshot, messages: [message("sent", id, content)] };
  });
  vi.mocked(api.getTaskQueue).mockResolvedValue({ supported: true, items: [] });
  vi.mocked(api.enqueueTaskMessage).mockResolvedValue({ seq: 1 });
  vi.mocked(api.cancelTask).mockReturnValue(stopped.promise);
  renderPage();
  await screen.findByRole("heading", { name: existing.description });
  expect((screen.getByRole("button", { name: "发送" }) as HTMLButtonElement).disabled).toBe(true);
  compose("开始检查");
  await clickSend();
  await screen.findByRole("button", { name: "停止" });
  expect(api.sendTaskMessage).toHaveBeenCalledTimes(1);
  compose("补充要求");
  await waitFor(() => expect((screen.getByRole("button", { name: "发送" }) as HTMLButtonElement).disabled).toBe(false));
  await clickSend();
  await waitFor(() => expect(api.enqueueTaskMessage).toHaveBeenCalledWith(
    existing.id, "补充要求", "queue", expect.any(String), [],
  ));
  expect(api.cancelTask).not.toHaveBeenCalled();
  compose("还没想好");
  expect(screen.queryByRole("button", { name: "停止" })).toBeNull();
  compose("   ");
  fireEvent.click(screen.getByRole("button", { name: "停止" }));
  const busy = await screen.findByRole("button", { name: "正在停止" });
  expect((busy as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(busy);
  await waitFor(() => expect(api.cancelTask).toHaveBeenCalledWith(existing.id));
  snapshot = { ...existing, status: "cancelled" };
  stopped.resolve(snapshot);
  await screen.findByRole("button", { name: "发送" });
  expect(api.cancelTask).toHaveBeenCalledTimes(1);
  expect(api.sendTaskMessage).toHaveBeenCalledTimes(1);
  expect(api.enqueueTaskMessage).toHaveBeenCalledTimes(1);
});

it("does not turn attachment uploading into task cancellation", async () => {
  const existing = task("task-1", "已有对话", "running");
  const upload = deferred<{ id: string; name: string; size: number; mime: string }>();
  vi.mocked(api.listTasks).mockResolvedValue([existing]);
  vi.mocked(api.uploadAttachment).mockReturnValue(upload.promise);
  renderPage();
  await screen.findByRole("button", { name: /^停止$/ });
  fireEvent.change(screen.getByLabelText("选择附件"), { target: { files: [new File(["a"], "a.txt")] } });
  const uploading = await screen.findByRole("button", { name: "附件上传中" });
  expect((uploading as HTMLButtonElement).disabled).toBe(true);
  expect(screen.queryByRole("button", { name: /^停止$/ })).toBeNull();
  upload.resolve({ id: "a", name: "a.txt", size: 1, mime: "text/plain" });
  await screen.findByText("a.txt");
  expect(vi.mocked(api.cancelTask)).not.toHaveBeenCalled();
});

it("restores a slow upload to its original conversation after a task switch", async () => {
  const first = task("task-1", "第一个对话");
  const second = task("task-2", "第二个对话");
  const upload = deferred<{ id: string; name: string; size: number; mime: string }>();
  vi.mocked(api.listTasks).mockResolvedValue([first, second]);
  vi.mocked(api.uploadAttachment).mockReturnValue(upload.promise);
  renderPage();
  await screen.findByRole("heading", { name: "第一个对话" });
  fireEvent.change(screen.getByLabelText("选择附件"), {
    target: { files: [new File(["first"], "first.txt")] },
  });
  await screen.findByRole("button", { name: "附件上传中" });
  fireEvent.click(screen.getByRole("button", { name: /第二个对话/ }));
  await screen.findByRole("heading", { name: "第二个对话" });
  compose("第二个对话的草稿");
  upload.resolve({ id: "first-upload", name: "first.txt", size: 5, mime: "text/plain" });
  await screen.findByDisplayValue("第二个对话的草稿");
  expect(screen.queryByText("first.txt")).toBeNull();
  expect(window.localStorage.getItem("flux.solo.draft.v1.local.task.task-1")).toContain("first-upload");
  expect(window.localStorage.getItem("flux.solo.draft.v1.local.task.task-2")).not.toContain("first-upload");
  fireEvent.click(screen.getByRole("button", { name: /第一个对话/ }));
  await screen.findByText("first.txt");
});

it("reuses a failed proposal retry id and replaces it after a permanent rejection", async () => {
  const existing = task("task-1", "失败后继续修复", "failed");
  vi.mocked(useDesktopWorkspace).mockReturnValue({ taskId: existing.id, projectId: project.id, initializeProject: vi.fn() } as unknown as ReturnType<typeof useDesktopWorkspace>);
  vi.mocked(api.listTasks).mockResolvedValue([existing]);
  vi.mocked(api.listChanges).mockResolvedValue([failedChange(existing.id)]);
  vi.mocked(api.getTask).mockResolvedValue(existing);
  vi.mocked(api.continueTask)
    .mockRejectedValueOnce(new ApiError("连接中断", "network_error", 0))
    .mockRejectedValueOnce(new ApiError("连接中断", "network_error", 0))
    .mockRejectedValueOnce(new ApiError("请求无效", "bad_request", 400))
    .mockResolvedValue({ task: existing, messages: [] });
  renderPage();
  const retry = await screen.findByRole("button", { name: "带着验证结果继续修复" });
  for (let attempt = 0; attempt < 4; attempt += 1) {
    await waitFor(() => expect((retry as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(retry);
    await waitFor(() => expect(vi.mocked(api.continueTask)).toHaveBeenCalledTimes(attempt + 1));
  }
  const ids = vi.mocked(api.continueTask).mock.calls.map((call) => call[4]);
  expect(ids[0]).toBe(ids[1]);
  expect(ids[1]).toBe(ids[2]);
  expect(ids[3]).not.toBe(ids[2]);
  expect(vi.mocked(api.continueTask).mock.calls.every((call) => call[0] === existing.id && call[2] === "change-1")).toBe(true);
});

it("keeps the created conversation and offers a real retry when its first read fails", async () => {
  const created = task("created-1", "创建后读取");
  vi.mocked(api.listTasks).mockResolvedValue([]);
  vi.mocked(api.createTask).mockResolvedValue(created);
  vi.mocked(api.listTaskMessages)
    .mockRejectedValueOnce(new ApiError("暂时无法读取", "network_error", 0))
    .mockResolvedValueOnce({ items: [message("message-1", created.id, "创建后读取")], hasMore: false });
  renderPage();
  await screen.findByRole("heading", { name: "新建对话" });
  compose("创建后读取");
  await clickSend();
  await screen.findByText("暂时无法读取");
  expect(screen.queryByDisplayValue("创建后读取")).toBeNull();
  expect(vi.mocked(api.createTask)).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "重新读取" }));
  await waitFor(() => expect(document.querySelector(".bubble")?.textContent).toContain("创建后读取"));
  expect(vi.mocked(api.createTask)).toHaveBeenCalledTimes(1);
});

it("keeps a newly created conversation when the initial task list arrives late", async () => {
  const initialList = deferred<Task[]>();
  vi.mocked(api.listTasks).mockReturnValue(initialList.promise);
  vi.mocked(api.createTask).mockResolvedValue(task("created-1", "新建后保留"));
  renderPage();
  await screen.findByRole("heading", { name: "新建对话" });
  await waitFor(() => expect(vi.mocked(api.listProjects)).toHaveBeenCalled());
  compose("新建后保留");
  await clickSend();
  await screen.findByRole("heading", { name: "新建后保留" });
  initialList.resolve([]);
  await waitFor(() => expect(vi.mocked(api.listTasks)).toHaveBeenCalledTimes(1));
  expect(screen.getByRole("heading", { name: "新建后保留" })).toBeTruthy();
  expect(screen.getByRole("button", { name: /新建后保留/ })).toBeTruthy();
});

it("restores a task-scoped draft on a direct task locator", async () => {
  const existing = task("task-1", "定位任务");
  vi.mocked(api.listTasks).mockResolvedValue([existing]);
  window.localStorage.setItem("flux.solo.draft.v1.local.task.task-1", JSON.stringify({ text: "保留的定位草稿", attachments: [] }));
  renderPage("/?task=task-1");
  await screen.findByRole("heading", { name: "定位任务" });
  expect((screen.getByRole("textbox", { name: "任务需求或补充说明" }) as HTMLTextAreaElement).value).toBe("保留的定位草稿");
});

it("does not let a failed send overwrite another conversation's draft", async () => {
  const first = task("task-1", "第一个对话");
  const second = task("task-2", "第二个对话");
  const failedSend = deferred<unknown>();
  vi.mocked(api.listTasks).mockResolvedValue([first, second]);
  vi.mocked(api.sendTaskMessage).mockReturnValue(failedSend.promise as Promise<never>);
  renderPage();
  await screen.findByRole("heading", { name: "第一个对话" });
  compose("第一个对话待重试");
  await clickSend();
  fireEvent.click(screen.getByRole("button", { name: /第二个对话/ }));
  await screen.findByRole("heading", { name: "第二个对话" });
  compose("第二个对话的新草稿");
  failedSend.reject(new ApiError("连接中断", "network_error", 0));
  await screen.findByDisplayValue("第二个对话的新草稿");
  expect(window.localStorage.getItem("flux.solo.draft.v1.local.task.task-1")).toContain("第一个对话待重试");
  expect(window.localStorage.getItem("flux.solo.draft.v1.local.task.task-2")).toContain("第二个对话的新草稿");
});
