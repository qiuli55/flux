// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { api } from "../../api/client";
import type { Task } from "../../api/types";
import { HandoffDialog } from "./HandoffDialog";

vi.mock("../../api/client", () => ({
  api: { createTask: vi.fn(), createTaskHandoff: vi.fn() },
}));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const source = {
  id: "source",
  agent_id: "agent",
  project_id: "project",
  decision_mode: "manual",
  permission_mode: "plan",
} as Task;

it("sends the scoped reference and new request while keeping the preview display-only", async () => {
  vi.mocked(api.createTaskHandoff).mockResolvedValue({
    schema_version: 2,
    package: { schema_version: 2, task_id: source.id, source_revision: "revision" },
    source_ref: "scoped-reference",
    preview: "原测试失败断言",
  });
  const created = { id: "new-task" } as Task;
  vi.mocked(api.createTask).mockResolvedValue(created);
  const onCreated = vi.fn();
  render(<HandoffDialog task={source} onClose={() => {}} onCreated={onCreated} />);

  await screen.findByText("原测试失败断言");
  expect(api.createTaskHandoff).toHaveBeenCalledWith(source.id);
  expect(api.createTask).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText("接下来要做什么？"), { target: { value: " 修复失败断言 " } });
  fireEvent.click(screen.getByRole("button", { name: "新建对话" }));
  expect(api.createTask).toHaveBeenCalledExactlyOnceWith({
    description: "修复失败断言",
    source_ref: "scoped-reference",
    project_id: "project",
    agent_id: "agent",
    model: undefined,
    key_id: undefined,
    decision_mode: "manual",
    permission_mode: "plan",
    start: false,
  });
  await vi.waitFor(() => expect(onCreated).toHaveBeenCalledWith(created));
});

it("leaves creation disabled when the server cannot provide a versioned reference", async () => {
  vi.mocked(api.createTaskHandoff).mockRejectedValue(new Error("请将当前设备的 Flux 更新到支持上下文交接的版本"));
  render(<HandoffDialog task={source} onClose={() => {}} onCreated={() => {}} />);

  const notice = await screen.findByRole("alert");
  expect(notice.textContent).toContain("更新");
  fireEvent.change(screen.getByLabelText("接下来要做什么？"), { target: { value: "修复失败断言" } });
  const create = screen.getByRole("button", { name: "新建对话" }) as HTMLButtonElement;
  expect(create.disabled).toBe(true);
  expect(api.createTask).not.toHaveBeenCalled();
});
