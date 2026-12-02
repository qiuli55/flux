// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { api } from "../api/client";
import type { PhoneQueueStatus } from "../api/types";
import { PhoneQueueIndicator } from "./PhoneQueueIndicator";

vi.mock("../api/client", () => ({ api: { phoneQueueStatus: vi.fn() } }));

const IDLE: PhoneQueueStatus = {
  enabled: true,
  running: true,
  has_credentials: true,
  device_id: "device-0001",
  phase: "idle",
  current: null,
  last_error: "",
  last_poll_at: "2026-12-02T00:00:00Z",
  next_poll_at: "2026-12-02T00:01:00Z",
  supported_kinds: ["create_doc", "create_page"],
  unsupported_kinds: ["organize", "create_design"],
};

beforeEach(() => {
  vi.mocked(api.phoneQueueStatus).mockResolvedValue(IDLE);
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("shows the running task title, stage and progress", async () => {
  vi.mocked(api.phoneQueueStatus).mockResolvedValue({
    ...IDLE,
    phase: "running",
    current: {
      task_id: "task-0001",
      kind: "create_doc",
      title: "写一份周报",
      stage: "generate",
      progress: 45,
      started_at: "2026-12-02T00:00:10Z",
    },
  });
  render(<PhoneQueueIndicator />);

  expect(await screen.findByText("正在处理手机发来的任务")).toBeTruthy();
  expect(screen.getByText("写一份周报")).toBeTruthy();
  expect(screen.getByText("生成内容 · 45%")).toBeTruthy();
});

it("stays hidden while the queue is idle", async () => {
  render(<PhoneQueueIndicator />);
  await waitFor(() => expect(api.phoneQueueStatus).toHaveBeenCalled());

  expect(screen.queryByText("正在处理手机发来的任务")).toBeNull();
  expect(screen.queryByRole("status")).toBeNull();
});
