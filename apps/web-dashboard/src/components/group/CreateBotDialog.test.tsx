// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import { CreateBotDialog } from "./CreateBotDialog";

vi.mock("../../api/client", () => ({ api: { createTask: vi.fn() } }));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("does not create a task when Enter confirms Chinese composition", async () => {
  vi.mocked(api.createTask).mockRejectedValue(new Error("offline"));
  render(<CreateBotDialog open onClose={vi.fn()} onCreated={vi.fn()} />);
  const name = screen.getByRole("textbox", { name: /名称/ });
  fireEvent.change(name, { target: { value: "中文任务" } });
  fireEvent.keyDown(name, { key: "Enter", isComposing: true, keyCode: 229 });
  expect(api.createTask).not.toHaveBeenCalled();
  fireEvent.keyDown(name, { key: "Enter", isComposing: false });
  await screen.findByText("offline");
  expect(api.createTask).toHaveBeenCalledOnce();
  expect(name).toHaveProperty("value", "中文任务");
});
