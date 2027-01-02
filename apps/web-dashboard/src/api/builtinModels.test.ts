// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import {
  builtinModelActionUrl,
  builtinModelStateLabel,
  fetchBuiltinModelStatus,
  formatBuiltinBalance,
  parseBuiltinModelStatus,
} from "./builtinModels";
import { clearAuth, setAuth } from "./auth";

function fixture(overrides: Record<string, unknown> = {}) {
  return {
    state: "ready",
    reason: "",
    balance_minor: 12345,
    currency: "cny",
    observed_at: "2026-12-22T08:00:00Z",
    models: [{ id: "model-a", display_name: "Model A" }],
    available_actions: ["top_up", "refresh"],
    action_links: {
      top_up: "https://newapi.example.test/console/topup?code=single-use",
      refresh: "https://newapi.example.test/api/me/builtin-models/status",
    },
    ...overrides,
  };
}

beforeEach(() => {
  localStorage.clear();
  clearAuth();
  setAuth({ accessToken: "access", refreshToken: "refresh", expiresAt: Date.now() + 600_000, user: { id: "7", username: "member" } });
});

afterEach(() => {
  delete window.fluxDesktop;
  clearAuth();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("parses a ready account without exposing a model key", () => {
  const status = parseBuiltinModelStatus(fixture());
  expect(status.currency).toBe("CNY");
  expect(status.models).toEqual([{ id: "model-a", display_name: "Model A" }]);
  expect(JSON.stringify(status)).not.toContain("sk-");
  expect(formatBuiltinBalance(status)).toMatch(/123[.,]45/);
});

it("distinguishes a zero balance from provisioning and unavailable balances", () => {
  expect(builtinModelStateLabel(parseBuiltinModelStatus(fixture({ balance_minor: 0 })))).toBe("余额不足");
  expect(builtinModelStateLabel(parseBuiltinModelStatus(fixture({ state: "pending", balance_minor: null, currency: "" })))).toBe("开通中");
  expect(formatBuiltinBalance(parseBuiltinModelStatus(fixture({ balance_minor: null, currency: "" })))).toBe("暂不可用");
});

it.each([
  { balance_minor: -1 },
  { balance_minor: 1.5 },
  { balance_minor: 100, currency: "" },
  { state: "unknown" },
  { models: [{ id: "same", display_name: "A" }, { id: "same", display_name: "B" }] },
  { observed_at: "not-a-date" },
])("rejects malformed account data %#", (value) => {
  expect(() => parseBuiltinModelStatus(fixture(value))).toThrow();
});

it("only opens declared HTTP(S) actions and ignores undeclared or credentialed links", () => {
  const status = parseBuiltinModelStatus(fixture({
    available_actions: ["recharge", "unknown", "recharge"],
    action_links: { recharge: "javascript:alert(1)", usage_records: "https://example.test/usage" },
  }));
  expect(builtinModelActionUrl(status, "recharge")).toBeNull();
  expect(builtinModelActionUrl(status, "usage_records")).toBeNull();
  expect(builtinModelActionUrl(parseBuiltinModelStatus(fixture({
    action_links: { recharge: "https://user:secret@example.test/topup" },
  })), "recharge")).toBeNull();
});

it("normalizes legacy actions without replacing explicit canonical links", () => {
  const status = parseBuiltinModelStatus(fixture({
    available_actions: ["recharge", "usage_records", "top_up", "refresh"],
    action_links: { recharge: "https://example.test/old", usage_records: "https://example.test/old-refresh", top_up: "https://example.test/new", refresh: "https://example.test/refresh" },
  }));
  expect(status.available_actions).toEqual(["top_up", "refresh"]);
  expect(builtinModelActionUrl(status, "recharge")).toBe("https://example.test/new");
  expect(builtinModelActionUrl(status, "usage_records")).toBe("https://example.test/refresh");
  expect(parseBuiltinModelStatus(fixture({ state: "zero_balance", balance_minor: 0 })).state).toBe("zero_balance");
  expect(parseBuiltinModelStatus(fixture({ state: "rate_limited" })).state).toBe("rate_limited");
});

it("queries the account cloud with the current bearer token", async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json(fixture()));
  vi.stubGlobal("fetch", fetch);
  expect((await fetchBuiltinModelStatus()).balance_minor).toBe(12345);
  expect(fetch.mock.calls[0]?.[0]).toBe("https://flux.qiuli55.top/api/me/builtin-models/status");
  expect(fetch.mock.calls[0]?.[1].headers.Authorization).toBe("Bearer access");
});

it("uses the authenticated local session proxy on desktop", async () => {
  window.fluxDesktop = { isDesktop: true } as Window["fluxDesktop"];
  const fetch = vi.fn().mockResolvedValue(Response.json(fixture()));
  vi.stubGlobal("fetch", fetch);
  expect((await fetchBuiltinModelStatus()).balance_minor).toBe(12345);
  expect(fetch.mock.calls[0]?.[0]).toBe("/api/v1/cloud/builtin-models/status");
  expect(fetch.mock.calls[0]?.[1].headers.Authorization).toBeUndefined();
});

it("renews an expired session once and does not invent a balance after failure", async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ detail: "expired" }, { status: 401 }))
    .mockResolvedValueOnce(Response.json({ success: true, data: { access_token: "renewed", refresh_token: "next", expires_in: 1800, user: { id: 7, username: "member" } } }))
    .mockResolvedValueOnce(Response.json(fixture({ balance_minor: 88 })));
  vi.stubGlobal("fetch", fetch);
  expect((await fetchBuiltinModelStatus()).balance_minor).toBe(88);
  expect(fetch).toHaveBeenCalledTimes(3);
  expect(fetch.mock.calls[2]?.[1].headers.Authorization).toBe("Bearer renewed");
});

it("requires login before any account-cloud request", async () => {
  clearAuth();
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  await expect(fetchBuiltinModelStatus()).rejects.toMatchObject({ status: 401 });
  expect(fetch).not.toHaveBeenCalled();
});

it.each([200, 401])("rejects the previous account’s status response (%i) after switching accounts", async (status) => {
  const send = vi.fn(async () => {
    setAuth({ accessToken: "other", refreshToken: "new", expiresAt: Date.now() + 600_000, user: { id: "8", username: "second" } });
    return Response.json(status === 200 ? fixture() : { detail: "expired" }, { status });
  });
  vi.stubGlobal("fetch", send);
  await expect(fetchBuiltinModelStatus()).rejects.toMatchObject({ status: 401 });
  expect(send).toHaveBeenCalledTimes(1);
});
