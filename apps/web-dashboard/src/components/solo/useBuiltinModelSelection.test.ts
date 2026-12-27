// @vitest-environment jsdom
import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { clearAuth, setAuth } from "../../api/auth";
import {
  authorizeBuiltinMessage,
  fetchBuiltinModelStatus,
  fetchBuiltinOffers,
  resolveBuiltinDevice,
} from "../../api/builtinModels";
import { useBuiltinModelSelection } from "./useBuiltinModelSelection";

vi.mock("../../api/builtinModels", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/builtinModels")>();
  return {
    ...actual,
    authorizeBuiltinMessage: vi.fn(),
    fetchBuiltinModelStatus: vi.fn(),
    fetchBuiltinOffers: vi.fn(),
    resolveBuiltinDevice: vi.fn(),
  };
});

const account = {
  state: "ready" as const,
  reason: "",
  balance_minor: 100,
  currency: "CNY",
  observed_at: "2026-12-22T08:00:00Z",
  models: [{ id: "model-a", display_name: "Model A" }],
  available_actions: [],
  action_links: {},
};
const offer = { model: "model-a", displayName: "Model A", offerId: "na_offer", priceVersion: "pv_1" };

beforeEach(() => {
  localStorage.clear();
  setAuth({ accessToken: "access", refreshToken: "refresh", expiresAt: Date.now() + 600_000, user: { id: "7", username: "member" } });
  vi.mocked(fetchBuiltinModelStatus).mockResolvedValue(account);
  vi.mocked(fetchBuiltinOffers).mockResolvedValue([offer]);
  vi.mocked(resolveBuiltinDevice).mockResolvedValue({ selected: "device-1", devices: [{ id: "device-1", name: "Current" }] });
  vi.mocked(authorizeBuiltinMessage).mockResolvedValue({ clientMessageId: "message-1", grantId: "na_grant" });
});

afterEach(() => {
  delete window.fluxDesktop;
  clearAuth();
  vi.resetAllMocks();
});

it("authorizes an existing paid task even when its selection is not locally active", async () => {
  const { result, unmount } = renderHook(() => useBuiltinModelSelection("codex"));
  await waitFor(() => expect(result.current.offers).toHaveLength(1));
  expect(result.current.selectedOffer).toBeNull();
  await expect(result.current.authorizeTask({ model_source: "flux", model: "model-a" })).resolves.toEqual({
    clientMessageId: "message-1",
    grantId: "na_grant",
  });
  expect(authorizeBuiltinMessage).toHaveBeenCalledWith(offer, "device-1");
  unmount();
});

it("never falls back when a paid task is absent from the current account catalog", async () => {
  const { result, unmount } = renderHook(() => useBuiltinModelSelection("codex"));
  await waitFor(() => expect(result.current.offers).toHaveLength(1));
  await expect(result.current.authorizeTask({ model_source: "flux", model: "other" })).rejects.toThrow("目录");
  expect(authorizeBuiltinMessage).not.toHaveBeenCalled();
  unmount();
});

it("blocks a zero balance and clears selection after account switching", async () => {
  vi.mocked(fetchBuiltinModelStatus).mockResolvedValue({ ...account, balance_minor: 0 });
  const { result, unmount } = renderHook(() => useBuiltinModelSelection("codex"));
  await waitFor(() => expect(result.current.offers).toHaveLength(1));
  act(() => result.current.setSelectedModel("model-a"));
  await expect(result.current.authorize()).rejects.toThrow("余额不足");
  expect(authorizeBuiltinMessage).not.toHaveBeenCalled();
  act(() => clearAuth());
  expect(result.current.selectedModel).toBe("");
  expect(result.current.offers).toEqual([]);
  await waitFor(() => expect(result.current.offers).toEqual([]));
  await waitFor(() => expect(result.current.loading).toBe(false));
  unmount();
});
