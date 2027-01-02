// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { clearAuth, logoutAuth, setAuth } from "../../api/auth";
import { fetchBuiltinModelStatus } from "../../api/builtinModels";
import { BuiltinAccountPanel } from "./BuiltinAccountPanel";

vi.mock("../../api/builtinModels", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/builtinModels")>();
  return { ...actual, fetchBuiltinModelStatus: vi.fn() };
});
vi.mock("../../api/auth", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/auth")>();
  return { ...actual, logoutAuth: vi.fn() };
});

const status = {
  state: "ready" as const,
  reason: "",
  balance_minor: 0,
  currency: "CNY",
  observed_at: "2026-12-22T08:00:00Z",
  models: [{ id: "model-a", display_name: "Model A" }],
  available_actions: ["top_up" as const],
  action_links: { top_up: "https://newapi.example.test/topup" },
};

beforeEach(() => {
  localStorage.clear();
  setAuth({ accessToken: "access", refreshToken: "refresh", expiresAt: Date.now() + 600_000, user: { id: "7", username: "member" } });
  vi.mocked(fetchBuiltinModelStatus).mockResolvedValue(status);
  vi.mocked(logoutAuth).mockResolvedValue();
  vi.stubGlobal("open", vi.fn(() => ({})));
});

afterEach(() => {
  cleanup();
  clearAuth();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

it("shows a real zero balance and rechecks after returning from recharge", async () => {
  render(<BuiltinAccountPanel />);
  expect(await screen.findByText("余额不足")).toBeTruthy();
  expect(screen.getByText(/0[.,]00/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "充值" }));
  expect(open).toHaveBeenCalledWith("https://newapi.example.test/topup", "_blank", "noopener,noreferrer");
  vi.mocked(fetchBuiltinModelStatus).mockResolvedValue({ ...status, balance_minor: 500 });
  fireEvent.focus(window);
  await waitFor(() => expect(fetchBuiltinModelStatus).toHaveBeenCalledTimes(2));
  expect(await screen.findByText("已开通")).toBeTruthy();
});

it("does not retain the previous account balance after an account switch", async () => {
  render(<BuiltinAccountPanel />);
  expect(await screen.findByText("余额不足")).toBeTruthy();
  vi.mocked(fetchBuiltinModelStatus).mockReturnValue(new Promise(() => undefined));
  act(() => {
    setAuth({ accessToken: "other", refreshToken: "other-refresh", expiresAt: Date.now() + 600_000, user: { id: "8", username: "other" } });
  });
  expect(screen.queryByText("余额不足")).toBeNull();
  expect(screen.getByText("other")).toBeTruthy();
  expect(screen.getAllByText("正在查询").length).toBeGreaterThan(0);
});

it("clears account data on logout and prevents duplicate logout requests", async () => {
  render(<BuiltinAccountPanel />);
  const button = await screen.findByRole("button", { name: "退出登录" });
  fireEvent.click(button);
  fireEvent.click(button);
  await waitFor(() => expect(logoutAuth).toHaveBeenCalledOnce());
  expect(screen.queryByText("余额不足")).toBeNull();
});
