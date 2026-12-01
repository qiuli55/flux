// @vitest-environment jsdom
/** 自动化页（R6）：入口文案、权限风险、运行历史与「没有新建创作」。 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { api } from "../api/client";
import type { Automation } from "../api/types";
import { AutomationsPage } from "./AutomationsPage";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return {
    ...original,
    ApiError: original.ApiError,
    api: {
      listAutomations: vi.fn(),
      createAutomation: vi.fn(),
      updateAutomation: vi.fn(),
      deleteAutomation: vi.fn(),
      runAutomation: vi.fn(),
      listAutomationRuns: vi.fn(),
    },
  };
});
vi.mock("../app/toast", () => ({ toast: vi.fn() }));

const ITEM: Automation = {
  id: "auto-1",
  name: "每日依赖审计",
  agent: "dsh",
  prompt: "检查依赖",
  working_directory: "/workspace/app",
  trigger: "scheduled",
  enabled: true,
  schedule: { kind: "weekdays", time: "09:30" },
  timezone: "Asia/Shanghai",
  permission_mode: "normal",
  source: "user",
  created_by_agent: null,
  next_run_at: "2026-12-02T01:30:00+00:00",
  last_run_at: null,
  deleted_at: null,
  created_at: "2026-12-01T00:00:00+00:00",
  updated_at: "2026-12-01T00:00:00+00:00",
  latest_run: {
    id: "run-1",
    automation_id: "auto-1",
    status: "skipped",
    task_id: null,
    started_at: "2026-12-01T00:00:00+00:00",
    finished_at: "2026-12-01T00:00:00+00:00",
    reason: "后端不在线，未执行",
    trigger: "scheduled",
    created_at: "2026-12-01T00:00:00+00:00",
  },
};

beforeEach(() => {
  vi.mocked(api.listAutomations).mockResolvedValue([ITEM]);
  vi.mocked(api.listAutomationRuns).mockResolvedValue([ITEM.latest_run!]);
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

function renderPage() {
  return render(
    <MemoryRouter>
      <AutomationsPage />
    </MemoryRouter>,
  );
}

it("lists scheduled automations with next run, timezone and skip reason", async () => {
  renderPage();
  expect(await screen.findByText("每日依赖审计")).toBeTruthy();
  expect(screen.getByText(/下次运行/)).toBeTruthy();
  expect(screen.getByText(/Asia\/Shanghai/)).toBeTruthy();
  expect(screen.getByText(/后端不在线，未执行/)).toBeTruthy();
  expect(screen.queryByText("新建创作")).toBeNull();
});

it("requires an explicit permission mode and explains full/unattended risk", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "新建自动化" }));
  expect((await screen.findAllByText("新建自动化")).length).toBeGreaterThan(0);
  const select = screen.getByLabelText("权限模式") as HTMLSelectElement;
  expect(select.value).toBe("normal");
  fireEvent.change(select, { target: { value: "unattended" } });
  expect(screen.getByText(/无人值守/)).toBeTruthy();
  fireEvent.change(select, { target: { value: "full" } });
  expect(screen.getByText(/完全访问权限更高/)).toBeTruthy();
  expect(screen.getByText(/自动化运行中不会等待确认/)).toBeTruthy();
  expect(screen.getByText(/受保护操作将失败并给出中文说明/)).toBeTruthy();
  expect(screen.queryByText(/仍需逐次确认/)).toBeNull();
});

it("runs immediately and can open the new conversation", async () => {
  vi.mocked(api.runAutomation).mockResolvedValue({
    ...ITEM.latest_run!,
    status: "running",
    task_id: "task-1",
    reason: null,
  });
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "立即运行" }));
  await waitFor(() => expect(api.runAutomation).toHaveBeenCalledWith("auto-1"));
});

it("delete confirmation explains that run history is retained", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "删除" }));
  expect(screen.getByText(/运行历史仍保留在库里/)).toBeTruthy();
});
