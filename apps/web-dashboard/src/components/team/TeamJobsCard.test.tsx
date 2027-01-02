// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api } from "../../api/client";
import { TeamJobsCard } from "./TeamJobsCard";

vi.mock("../../api/client", () => ({
  api: {
    listTeamJobs: vi.fn(),
    getTask: vi.fn(),
    listTeamMessages: vi.fn(),
    steerTeamJob: vi.fn(),
  },
}));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const job = {
  id: "j1",
  parent_task_id: "p1",
  status: "running",
  members: [
    { task_id: "t1", agent_id: "a1", model: "m1", label: "研究员", title: "调研竞品" },
    { task_id: "t2", agent_id: "a2", model: "", label: "", title: "整理价格" },
  ],
  summary: null,
  finished_at: null,
  created_at: null,
};

describe("TeamJobsCard", () => {
  it("没有协同记录时不渲染", async () => {
    vi.mocked(api.listTeamJobs).mockResolvedValue([]);
    const { container } = render(<TeamJobsCard taskId="p1" />);
    await waitFor(() => expect(api.listTeamJobs).toHaveBeenCalled());
    expect(container.firstChild).toBeNull();
  });

  it("运行中的协同展示成员与子任务状态", async () => {
    vi.mocked(api.listTeamJobs).mockResolvedValue([job]);
    vi.mocked(api.getTask).mockImplementation(
      async (id: string) => ({ id, status: id === "t1" ? "completed" : "running" }) as never,
    );
    render(<TeamJobsCard taskId="p1" />);

    await screen.findByText("团队协同 · 2 个子 Agent");
    expect(screen.getByText("研究员")).toBeTruthy();
    expect(screen.getByText("整理价格")).toBeTruthy();
    await screen.findByText("已完成 1/2");
  });

  it("展开后切换到消息板并发送 steer", async () => {
    vi.mocked(api.listTeamJobs).mockResolvedValue([job]);
    vi.mocked(api.getTask).mockImplementation(
      async (id: string) => ({ id, status: "running" }) as never,
    );
    vi.mocked(api.listTeamMessages).mockResolvedValue([]);
    vi.mocked(api.steerTeamJob).mockResolvedValue({ resumed: ["t1"], already_running: [] });
    render(<TeamJobsCard taskId="p1" />);

    fireEvent.click(await screen.findByText("团队协同 · 2 个子 Agent"));
    fireEvent.click(screen.getByRole("tab", { name: "消息板" }));
    const input = await screen.findByPlaceholderText(/给 worker 追加指令/);
    fireEvent.change(input, { target: { value: "补充要求" } });
    fireEvent.click(screen.getByText("发送"));
    await waitFor(() =>
      expect(api.steerTeamJob).toHaveBeenCalledWith("j1", "补充要求", "all"),
    );
  });
});
