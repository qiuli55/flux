// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import { CreateBotDialog } from "./CreateBotDialog";
import { authorizeBuiltinMessage } from "../../api/builtinModels";

vi.mock("../../api/client", () => ({ api: { createTask: vi.fn() } }));
vi.mock("../../api/builtinModels", () => ({ authorizeBuiltinMessage: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("authorizes the first paid message and starts it through task acceptance", async () => {
  vi.mocked(authorizeBuiltinMessage).mockResolvedValue({ clientMessageId: "message-1", grantId: "na_grant" });
  vi.mocked(api.createTask).mockResolvedValue({ id: "task-1" } as Awaited<ReturnType<typeof api.createTask>>);
  const created = vi.fn();
  render(<CreateBotDialog
    open
    onClose={vi.fn()}
    onCreated={created}
    initialName="付费任务"
    builtinOffer={{ model: "model-a", displayName: "Model A", offerId: "na_offer", priceVersion: "pv_1" }}
    builtinDeviceId="device-1"
  />);
  fireEvent.click(screen.getByRole("button", { name: "创建" }));
  await screen.findByRole("button", { name: "创建" });
  expect(authorizeBuiltinMessage).toHaveBeenCalledWith(expect.objectContaining({ model: "model-a" }), "device-1");
  expect(api.createTask).toHaveBeenCalledWith(expect.objectContaining({
    description: "付费任务",
    model_source: "flux",
    model: "model-a",
    offer_id: "na_offer",
    price_version: "pv_1",
    selection_revision: 1,
    client_message_id: "message-1",
    grant_id: "na_grant",
    start: true,
  }));
  expect(created).toHaveBeenCalled();
});

it("keeps the creation dialog open when paid authorization fails", async () => {
  vi.mocked(authorizeBuiltinMessage).mockRejectedValue(new Error("余额不足"));
  render(<CreateBotDialog
    open
    onClose={vi.fn()}
    onCreated={vi.fn()}
    initialName="保留这条需求"
    builtinOffer={{ model: "model-a", displayName: "Model A", offerId: "na_offer", priceVersion: "pv_1" }}
    builtinDeviceId="device-1"
  />);
  fireEvent.click(screen.getByRole("button", { name: "创建" }));
  expect(await screen.findByText("余额不足")).toBeTruthy();
  expect(api.createTask).not.toHaveBeenCalled();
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
