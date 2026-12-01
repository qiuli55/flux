// @vitest-environment jsdom
/**
 * 主助理页：仍是 Supervisor 工单看板，但标题/说明与页头态势区按 2026-12-01 的
 * 「主助理」方案呈现。这里锁定用户可见名称、全局工作情况与项目进度的位置，
 * 以及「没有聊天输入 / 权限模式选择器」的边界。
 */
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { api } from "../api/client";
import type {
  SupervisorOverview,
  SupervisorTicket,
  SupervisorTimelineItem,
} from "../api/types";
import { AssistantPage } from "./AssistantPage";

vi.mock("../api/client", () => ({
  api: {
    supervisorOverview: vi.fn(),
    supervisorObservations: vi.fn(),
    supervisorReports: vi.fn(),
    supervisorTimeline: vi.fn(),
    updateSupervisorSettings: vi.fn(),
    supervisorWatchdog: vi.fn(),
    supervisorProcess: vi.fn(),
    supervisorAssess: vi.fn(),
    supervisorPlan: vi.fn(),
    supervisorDispatchTicket: vi.fn(),
    supervisorRetryTicket: vi.fn(),
    supervisorStopTicket: vi.fn(),
    supervisorTicket: vi.fn(),
  },
}));
vi.mock("../app/toast", () => ({ toast: vi.fn() }));

function ticket(id: string, stage: SupervisorTicket["stage"]): SupervisorTicket {
  return {
    id,
    thread_id: "thread-1",
    parent_ticket_id: null,
    project_id: null,
    task_id: null,
    plan_key: id,
    title: `工单 ${id}`,
    description: "",
    role: "developer",
    depends_on: [],
    degraded: false,
    sequence: 1,
    stage,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    assignment: null,
    report: null,
  };
}

const overview: SupervisorOverview = {
  settings: {
    accept_mode: "observe",
    model_provider: "test-provider",
    model_name: "test-model",
    max_tickets_per_thread: 3,
    max_ticket_depth: 2,
    max_concurrent_runs: 2,
    updated_at: null,
  },
  counts: { intake: 1, running: 2, done: 1 },
  tickets: [
    ticket("t-1", "intake"),
    ticket("t-2", "running"),
    ticket("t-3", "running"),
    ticket("t-4", "done"),
  ],
  pending_outbox: 4,
};

const timelineItem: SupervisorTimelineItem = {
  at: new Date().toISOString(),
  kind: "ticket",
  id: "t-4",
  title: "完成登录页改造",
  status: "done",
};

beforeEach(() => {
  vi.mocked(api.supervisorOverview).mockResolvedValue(overview);
  vi.mocked(api.supervisorObservations).mockResolvedValue([]);
  vi.mocked(api.supervisorReports).mockResolvedValue([]);
  vi.mocked(api.supervisorTimeline).mockResolvedValue([timelineItem]);
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/assistant"]}>
      <AssistantPage />
    </MemoryRouter>,
  );
}

it("shows the 主助理 title, exact description and the four kanban sections", async () => {
  renderPage();

  expect(
    screen.getByRole("heading", { level: 1, name: "主助理" }),
  ).toBeTruthy();
  expect(
    screen.getByText("主助理掌握全部对话的工作情况和项目进度"),
  ).toBeTruthy();

  const nav = screen.getByRole("navigation", { name: "页面分区" });
  for (const label of ["工单看板", "观察事件", "报告与时间线", "运行设置"]) {
    expect(within(nav).getByRole("button", { name: label })).toBeTruthy();
  }

  await screen.findAllByText("完成登录页改造");
});

it("puts global status and project progress above the section navigation", async () => {
  renderPage();
  await screen.findAllByText("完成登录页改造");

  const global = screen.getByRole("region", { name: "全局工作情况" });
  const progress = screen.getByRole("region", { name: "项目进度" });
  const nav = screen.getByRole("navigation", { name: "页面分区" });

  expect(
    global.compareDocumentPosition(nav) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    progress.compareDocumentPosition(nav) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();

  expect(within(global).getByText("观察事件")).toBeTruthy();
  expect(within(global).getByText("已收尾工单")).toBeTruthy();
  expect(within(progress).getByText("项目进度")).toBeTruthy();
  expect(within(progress).getByText("已收尾 1 / 共 4 张工单")).toBeTruthy();
  expect(within(progress).getByText("25%")).toBeTruthy();
  expect(within(progress).getByText("执行中 2")).toBeTruthy();
  expect(within(progress).getByText("完成登录页改造")).toBeTruthy();
});

it("has no chat input, permission-mode or thinking-level selector", async () => {
  renderPage();
  await screen.findAllByText("完成登录页改造");

  expect(screen.queryByRole("textbox")).toBeNull();
  expect(document.querySelector("textarea")).toBeNull();
  expect(screen.queryByText(/权限模式|思考档位/)).toBeNull();
});

it("explains the empty progress state without inventing metrics", async () => {
  vi.mocked(api.supervisorOverview).mockResolvedValue({
    ...overview,
    counts: {},
    tickets: [],
    pending_outbox: 0,
  });
  vi.mocked(api.supervisorTimeline).mockResolvedValue([]);

  renderPage();

  const progress = screen.getByRole("region", { name: "项目进度" });
  expect(
    await within(progress).findByText("还没有动态，事件、工单与报告会汇总到这里"),
  ).toBeTruthy();
  expect(within(progress).getByText("还没有工单")).toBeTruthy();
});
