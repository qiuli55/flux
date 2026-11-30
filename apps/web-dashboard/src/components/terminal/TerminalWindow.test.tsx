// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import type { TerminalSession } from "../../api/types";
import { openTerminalWindow } from "../../app/terminalWindow";
import { TerminalWindow } from "./TerminalWindow";

vi.mock("../../api/client", () => ({
  api: {
    listTerminalSessions: vi.fn(),
    createTerminalSession: vi.fn(),
    getTerminalSession: vi.fn(),
    runTerminalCommand: vi.fn(),
    stopTerminalSession: vi.fn(),
  },
  terminalStreamUrl: () => "/terminal/events",
}));
const session = {
  id: "terminal-1",
  status: "active",
  workspace_root: "/workspace",
} as TerminalSession;
beforeEach(() => {
  vi.mocked(api.listTerminalSessions).mockResolvedValue([session]);
  vi.stubGlobal(
    "EventSource",
    class extends EventTarget {
      close() {}
    },
  );
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

async function open() {
  render(
    <>
      <button onClick={openTerminalWindow}>观察命令</button>
      <TerminalWindow />
    </>,
  );
  const trigger = screen.getByRole("button", { name: "观察命令" });
  trigger.focus();
  fireEvent.click(trigger);
  const input = await screen.findByRole("textbox", { name: "终端命令" });
  await waitFor(() => expect(input).toHaveProperty("disabled", false));
  return { trigger, input };
}

it("focuses the terminal when opened and restores its actual opener on close", async () => {
  const { input, trigger } = await open();
  await waitFor(() => expect(document.activeElement).toBe(input));
  fireEvent.click(screen.getByRole("button", { name: /关闭窗口/ }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(trigger);
  expect(api.stopTerminalSession).not.toHaveBeenCalled();
});

it("preserves a failed command, prevents duplicate submissions and allows retry", async () => {
  const { input } = await open();
  let rejectCommand!: (error: Error) => void;
  vi.mocked(api.runTerminalCommand).mockImplementationOnce(
    () =>
      new Promise((_, reject) => {
        rejectCommand = reject;
      }),
  );
  fireEvent.change(input, { target: { value: "git status" } });
  fireEvent.click(screen.getByRole("button", { name: "执行" }));
  fireEvent.submit(input.closest("form")!);
  expect(api.runTerminalCommand).toHaveBeenCalledOnce();
  expect(input).toHaveProperty("disabled", false);
  expect(input).toHaveProperty("readOnly", true);
  expect(document.activeElement).toBe(input);
  rejectCommand(new Error("终端连接中断"));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "终端连接中断",
  );
  expect(input).toHaveProperty("value", "git status");
  vi.mocked(api.runTerminalCommand).mockResolvedValueOnce({} as never);
  fireEvent.click(screen.getByRole("button", { name: "执行" }));
  await waitFor(() => expect(api.runTerminalCommand).toHaveBeenCalledTimes(2));
});

it("closes with Escape without stopping the session", async () => {
  const { input, trigger } = await open();
  input.focus();
  fireEvent.keyDown(input, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(trigger);
  expect(api.stopTerminalSession).not.toHaveBeenCalled();
});
