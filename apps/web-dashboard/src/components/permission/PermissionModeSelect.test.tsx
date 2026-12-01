// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { api } from "../../api/client";
import type { PermissionMode, Task } from "../../api/types";
import { PermissionModeSelect } from "./PermissionModeSelect";
import { useTaskPermissionMode } from "./useTaskPermissionMode";

vi.mock("../../api/client", () => ({
  api: { setPermissionMode: vi.fn() },
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("renders the four product-specified Chinese labels", () => {
  render(
    <PermissionModeSelect value="normal" onChange={vi.fn()} />,
  );
  const select = screen.getByRole("combobox", { name: "权限模式" }) as HTMLSelectElement;
  expect([...select.options].map((option) => option.textContent)).toEqual([
    "Plan · 只读",
    "正常",
    "完全访问",
    "免审核",
  ]);
});

function Harness({
  taskId,
  taskMode,
  defaultMode = "normal",
}: {
  taskId: string | null;
  taskMode: PermissionMode | null;
  defaultMode?: PermissionMode;
}) {
  const { mode, busy, change } = useTaskPermissionMode({
    taskId,
    taskPermissionMode: taskMode,
    defaultMode,
    onTaskUpdated: (task: Task) => {
      // 模拟页面把接口返回值写回任务列表
      taskMode = task.permission_mode;
    },
    onError: vi.fn(),
  });
  return (
    <>
      <output aria-label="当前权限">{mode}</output>
      <PermissionModeSelect
        value={mode}
        onChange={(next) => void change(next)}
        disabled={busy}
      />
    </>
  );
}

it("switches an existing task normal → plan → normal through the API and follows the response", async () => {
  const base = { id: "task-1", permission_mode: "normal" } as Task;
  vi.mocked(api.setPermissionMode)
    .mockResolvedValueOnce({
      ...base,
      permission_mode: "plan",
      previous_mode: "normal",
      effective_from: "next_message",
    })
    .mockResolvedValueOnce({
      ...base,
      permission_mode: "normal",
      previous_mode: "plan",
      effective_from: "next_message",
    });

  render(<Harness taskId="task-1" taskMode="normal" />);
  const select = screen.getByRole("combobox", { name: "权限模式" }) as HTMLSelectElement;

  fireEvent.change(select, { target: { value: "plan" } });
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toBe("plan"),
  );
  expect(api.setPermissionMode).toHaveBeenNthCalledWith(1, "task-1", "plan");

  fireEvent.change(select, { target: { value: "normal" } });
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toBe("normal"),
  );
  expect(api.setPermissionMode).toHaveBeenNthCalledWith(2, "task-1", "normal");
});

it("keeps the old mode and surfaces the Chinese rejection when the engine refuses", async () => {
  vi.mocked(api.setPermissionMode).mockRejectedValueOnce(
    new Error("当前执行 Agent（某引擎）不支持「免审核」权限模式，本次权限设定未生效。"),
  );
  const onError = vi.fn();
  function ErrorHarness() {
    const { mode, change } = useTaskPermissionMode({
      taskId: "task-2",
      taskPermissionMode: "normal",
      defaultMode: "normal",
      onError,
    });
    return (
      <>
        <output aria-label="当前权限">{mode}</output>
        <PermissionModeSelect value={mode} onChange={(next) => void change(next)} />
      </>
    );
  }
  render(<ErrorHarness />);
  fireEvent.change(screen.getByRole("combobox", { name: "权限模式" }), {
    target: { value: "unattended" },
  });
  await waitFor(() => expect(onError).toHaveBeenCalledOnce());
  expect(screen.getByRole("status").textContent).toBe("normal");
});

it("uses the configured default for a new conversation until the user overrides it", () => {
  render(<Harness taskId={null} taskMode={null} defaultMode="full" />);
  expect(screen.getByRole("status").textContent).toBe("full");
  expect(api.setPermissionMode).not.toHaveBeenCalled();
});
