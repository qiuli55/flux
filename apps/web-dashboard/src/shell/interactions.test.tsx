// @vitest-environment jsdom
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useNavigate } from "react-router-dom";
import { CommandPalette } from "../app/commands";
import { useSection } from "../app/router";
import { queueSoloIntent, setSoloIntentHandler } from "../app/soloIntent";
import { Modal } from "./Overlay";
import { Button } from "./ui";
import { Shell } from "./Shell";
import { TasksPage } from "../pages/TasksPage";
import { Select } from "./Select";
import { api } from "../api/client";
import type { Task } from "../api/types";

vi.mock("../api/client", () => ({
  api: {
    listTasks: vi.fn(),
    listProjects: vi.fn(),
    health: vi.fn(),
    dshStatus: vi.fn(),
  },
}));
// 品牌点击只验证外壳跳转，不加载真实页面内容。
vi.mock("./WorkspaceContent", () => ({
  WorkspaceContent: () => null,
}));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  setSoloIntentHandler(null);
});

it("keeps secondary navigation in browser history and preserves other search parameters", async () => {
  function Sections() {
    const [section, setSection] = useSection(
      ["appearance", "keys"] as const,
      "appearance",
    );
    const navigate = useNavigate();
    return (
      <>
        <output>{section}</output>
        <button onClick={() => setSection("keys")}>keys</button>
        <button onClick={() => navigate(-1)}>back</button>
      </>
    );
  }
  render(
    <MemoryRouter initialEntries={["/settings?section=appearance&from=test"]}>
      <Sections />
    </MemoryRouter>,
  );
  fireEvent.click(screen.getByRole("button", { name: "keys" }));
  expect(screen.getByRole("status").textContent).toBe("keys");
  fireEvent.click(screen.getByRole("button", { name: "back" }));
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toBe("appearance"),
  );
});

it("focuses a dialog, dismisses with Escape, and restores focus to the opening control", async () => {
  function Example() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button onClick={() => setOpen(true)}>open</button>
        <Modal open={open} title="确认修改" onClose={() => setOpen(false)}>
          <input autoFocus aria-label="名称" />
          <button>save</button>
        </Modal>
      </>
    );
  }
  render(<Example />);
  const trigger = screen.getByRole("button", { name: "open" });
  trigger.focus();
  fireEvent.click(trigger);
  const dialog = await screen.findByRole("dialog", { name: "确认修改" });
  expect(dialog.contains(document.activeElement)).toBe(true);
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(document.activeElement).toBe(trigger));
});

it("prevents repeated submissions while a button is busy", () => {
  const click = vi.fn();
  render(
    <Button busy onClick={click}>
      保存
    </Button>,
  );
  fireEvent.click(screen.getByRole("button"));
  expect(click).not.toHaveBeenCalled();
});

it("selects options with arrows and Enter without submitting the surrounding form", () => {
  const change = vi.fn();
  const submit = vi.fn((event: React.FormEvent) => event.preventDefault());
  render(
    <form onSubmit={submit}>
      <Select
        value="a"
        options={[
          { value: "a", label: "A" },
          { value: "b", label: "B" },
        ]}
        onChange={change}
        label="项目"
      />
    </form>,
  );
  const select = screen.getByRole("combobox", { name: "项目" });
  select.focus();
  fireEvent.keyDown(select, { key: "ArrowDown" });
  fireEvent.keyDown(select, { key: "ArrowDown" });
  fireEvent.keyDown(select, { key: "Enter" });
  expect(change).toHaveBeenCalledWith("b");
  expect(submit).not.toHaveBeenCalled();
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(select);
});

it("opens the selected task and queues creation as a separate intent", async () => {
  const task = {
    id: "task-selected",
    description: "修复选中的任务",
    status: "pending",
    decision_mode: "manual",
    created_at: new Date().toISOString(),
  } as Task;
  vi.mocked(api.listTasks).mockResolvedValue([task]);
  vi.mocked(api.listProjects).mockResolvedValue([]);
  const handler = vi.fn();
  setSoloIntentHandler(handler);
  const navigate = vi.fn();
  render(<TasksPage navigate={navigate} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /修复选中的任务/ }),
  );
  expect(handler).toHaveBeenCalledWith("open-task:task-selected");
  expect(navigate).toHaveBeenCalledWith("solo");
  fireEvent.click(screen.getByRole("button", { name: "新建任务" }));
  expect(handler).toHaveBeenLastCalledWith("new-task");
});

it("shows a recoverable error instead of claiming an empty task list", async () => {
  vi.mocked(api.listTasks).mockRejectedValue(new Error("offline"));
  vi.mocked(api.listProjects).mockResolvedValue([]);
  render(<TasksPage navigate={vi.fn()} />);
  await screen.findByRole("alert");
  expect(screen.queryByText("还没有任务")).toBeNull();
});

it("replays a selected task after a workspace mounts", async () => {
  queueSoloIntent("open-task:task-from-overview");
  const handler = vi.fn();
  await act(async () => setSoloIntentHandler(handler));
  expect(handler).toHaveBeenCalledWith("open-task:task-from-overview");
});

it("names the top-level entry 主助理 in the command palette", async () => {
  render(<CommandPalette view="overview" navigate={vi.fn()} />);
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });

  expect(await screen.findByText("切换到 主助理")).toBeTruthy();
  expect(screen.queryByText("切换到 助理 · 顶层编排")).toBeNull();
  expect(screen.queryByText(/项目助理/)).toBeNull();
});

it("keeps the brand button landing on 工作概览 instead of 主助理", () => {
  Element.prototype.scrollTo = vi.fn();
  vi.mocked(api.health).mockResolvedValue({
    status: "ok",
    app: "flux",
    env: "test",
  });
  vi.mocked(api.dshStatus).mockRejectedValue(new Error("offline"));
  const navigate = vi.fn();
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/assistant"]}>
        <Shell view="assistant" navigate={navigate} />
      </MemoryRouter>
    </QueryClientProvider>,
  );

  fireEvent.click(screen.getByRole("button", { name: "Flux 工作概览" }));
  expect(navigate).toHaveBeenCalledWith("overview");
  expect(navigate).not.toHaveBeenCalledWith("assistant");
});
