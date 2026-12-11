// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { KeyVaultPanel } from "./KeyVaultPanel";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return { ...original, api: { listApiKeys: vi.fn(), createApiKey: vi.fn() } };
});
vi.mock("../app/toast", () => ({ toast: vi.fn() }));
beforeEach(() => vi.mocked(api.listApiKeys).mockResolvedValue([]));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("keeps a failed key form and displays its error until retry", async () => {
  vi.mocked(api.createApiKey).mockRejectedValue(
    new ApiError("密钥库暂时不可写", "unavailable", 503),
  );
  render(<KeyVaultPanel />);
  fireEvent.click(screen.getByRole("button", { name: "添加密钥" }));
  const name = screen.getByRole("textbox", { name: /^名称/ });
  fireEvent.change(name, { target: { value: "测试供应商" } });
  fireEvent.change(screen.getByLabelText(/^API Key/), {
    target: { value: "test-placeholder-not-a-secret" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: /模型/ }), {
    target: { value: "test-model" },
  });
  fireEvent.click(screen.getByRole("button", { name: "创建" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "密钥库暂时不可写",
  );
  expect(name).toHaveProperty("value", "测试供应商");
  vi.mocked(api.createApiKey).mockResolvedValueOnce({} as never);
  fireEvent.click(screen.getByRole("button", { name: "创建" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(api.createApiKey).toHaveBeenCalledTimes(2);
});

it("explains missing fields inside the form instead of closing it", async () => {
  render(<KeyVaultPanel />);
  fireEvent.click(screen.getByRole("button", { name: "添加密钥" }));
  fireEvent.click(screen.getByRole("button", { name: "创建" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "请填写密钥名称",
  );
  expect(api.createApiKey).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog", { name: "添加密钥" })).toBeTruthy();
});

it("does not discard a form or submit twice while its request is pending", async () => {
  let complete!: (value: never) => void;
  vi.mocked(api.createApiKey).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  render(<KeyVaultPanel />);
  fireEvent.click(screen.getByRole("button", { name: "添加密钥" }));
  fireEvent.change(screen.getByRole("textbox", { name: /^名称/ }), {
    target: { value: "测试供应商" },
  });
  fireEvent.change(screen.getByLabelText(/^API Key/), {
    target: { value: "test-placeholder-not-a-secret" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: /模型/ }), {
    target: { value: "test-model" },
  });
  const save = screen.getByRole("button", { name: "创建" });
  fireEvent.click(save);
  fireEvent.click(save);
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(screen.getByRole("dialog", { name: "添加密钥" })).toBeTruthy();
  expect(api.createApiKey).toHaveBeenCalledOnce();
  complete({} as never);
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
});
