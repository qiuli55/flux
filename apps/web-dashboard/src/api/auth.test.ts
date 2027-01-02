// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";

beforeEach(() => { vi.resetModules(); localStorage.clear(); window.history.replaceState(null, "", "/ide?section=changes"); });
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); delete window.fluxDesktop; });

it("round-trips stored tokens without extending absolute expiry", async () => {
  const { getAuth, setAuth, isAuthValid } = await import("./auth");
  const session = { accessToken: "test-access", refreshToken: "test-refresh", expiresAt: Date.now() - 1000, user: { id: "7", username: "member" } };
  setAuth(session);
  expect(getAuth()).toEqual(session);
  expect(isAuthValid(getAuth())).toBe(false);
});

it("reuses a valid session without waiting on a cloud status request", async () => {
  const fetch = vi.fn(); vi.stubGlobal("fetch", fetch);
  const { setAuth, bootstrapAuth } = await import("./auth");
  setAuth({ accessToken: "test-access", refreshToken: "test-refresh", expiresAt: Date.now() + 600_000, user: null });
  expect(await bootstrapAuth()).toBe("authenticated");
  expect(fetch).not.toHaveBeenCalled();
});

it("does not treat session-status errors as cloud being unconfigured", async () => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("unavailable", { status: 503 })));
  const { bootstrapAuth } = await import("./auth");
  await expect(bootstrapAuth()).rejects.toThrow(/登录状态|连接/);
});

it("returns a login screen instead of redirecting Web before the user acts", async () => {
  const navigationError = vi.spyOn(console, "error");
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ success: true, data: { configured: true, authenticated: false } })));
  const { bootstrapAuth } = await import("./auth");
  expect(await bootstrapAuth()).toBe("login-required");
  expect(window.location.pathname + window.location.search).toBe("/ide?section=changes");
  expect(navigationError).not.toHaveBeenCalled();
});

it("submits the existing cloud adapter and persists only tokens, never password", async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json({ success: true, data: { access_token: "test-access", refresh_token: "test-refresh", expires_in: 1800, user: { id: 7, username: "member" } } }));
  vi.stubGlobal("fetch", fetch);
  const { loginWithPassword, getAuth } = await import("./auth");
  await loginWithPassword(" member@example.test ", "legacy");
  expect(fetch.mock.calls[0]?.[0]).toBe("/api/v1/cloud/login");
  expect(JSON.parse(fetch.mock.calls[0]?.[1].body)).toEqual({ identifier: "member@example.test", password: "legacy" });
  expect(getAuth()?.accessToken).toBe("test-access");
  expect(getAuth()?.user?.id).toBe("7");
  expect(localStorage.getItem("flux.cloud.session")).not.toContain("legacy");
});

it("removes a single-use callback code and reports exchange failure", async () => {
  window.history.replaceState(null, "", "/ide?code=expired-code&section=changes");
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json({ success: false, message: "登录码无效或已过期" }, { status: 401 })));
  const { bootstrapAuth } = await import("./auth");
  await expect(bootstrapAuth()).rejects.toThrow(/登录码|授权/);
  expect(window.location.search).toBe("?section=changes");
});

it("coalesces callback exchange across StrictMode consumers", async () => {
  window.history.replaceState(null, "", "/solo?code=single-use-code");
  const fetch = vi.fn().mockResolvedValue(Response.json({ success: true, data: { access_token: "access", refresh_token: "refresh", expires_in: 1800 } }));
  vi.stubGlobal("fetch", fetch);
  const { bootstrapAuth } = await import("./auth");
  expect(await Promise.all([bootstrapAuth(), bootstrapAuth()])).toEqual(["authenticated", "authenticated"]);
  expect(fetch).toHaveBeenCalledOnce();
  expect(window.location.search).toBe("");
});

it("keeps a session usable when private storage is unavailable", async () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
  const { getAuth, setAuth } = await import("./auth");
  const session = { accessToken: "access", refreshToken: "refresh", expiresAt: Date.now() + 60_000, user: null };
  setAuth(session); expect(getAuth()).toEqual(session);
});

it("rejects corrupt storage rather than resurrecting an in-memory session", async () => {
  const { getAuth, setAuth } = await import("./auth");
  setAuth({ accessToken: "access", refreshToken: "refresh", expiresAt: Date.now() + 60_000, user: null });
  localStorage.setItem("flux.cloud.session", "corrupt");
  expect(getAuth()).toBeNull();
});

it("renews an expired Web session before requesting configuration", async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json({ success: true, data: { access_token: "renewed", refresh_token: "successor", expires_in: 1800 } }));
  vi.stubGlobal("fetch", fetch);
  const { setAuth, bootstrapAuth, getAuth } = await import("./auth");
  setAuth({ accessToken: "expired", refreshToken: "previous", expiresAt: Date.now() - 1, user: null });
  expect(await bootstrapAuth()).toBe("authenticated");
  expect(fetch).toHaveBeenCalledOnce();
  expect(fetch.mock.calls[0]?.[0]).toBe("/api/v1/cloud/refresh");
  expect(getAuth()?.refreshToken).toBe("successor");
});

it("restores desktop identity and refresh token after reopening with empty browser storage", async () => {
  window.fluxDesktop = { isDesktop: true } as Window["fluxDesktop"];
  const fetch = vi.fn().mockResolvedValue(Response.json({ success: true, data: {
    configured: true,
    authenticated: true,
    access_token: "saved-access",
    refresh_token: "saved-refresh",
    expires_in: 1800,
    user: { id: 7, username: "member" },
  } }));
  vi.stubGlobal("fetch", fetch);
  const { bootstrapAuth, getAuth } = await import("./auth");
  expect(await bootstrapAuth()).toBe("authenticated");
  expect(getAuth()?.accessToken).toBe("saved-access");
  expect(getAuth()?.refreshToken).toBe("saved-refresh");
  expect(getAuth()?.user?.username).toBe("member");
  expect(JSON.parse(localStorage.getItem("flux.cloud.session") ?? "{}").user.username).toBe("member");
});

it("preserves a refresh token on a temporary connection failure and supports explicit retry", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ success: false, message: "连接暂不可用" }, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ success: true, data: { access_token: "renewed", refresh_token: "successor", expires_in: 1800 } }));
  vi.stubGlobal("fetch", fetch);
  const { setAuth, bootstrapAuth, getAuth } = await import("./auth");
  setAuth({ accessToken: "expired", refreshToken: "previous", expiresAt: Date.now() - 1, user: null });
  await expect(bootstrapAuth()).rejects.toThrow("连接暂不可用");
  expect(getAuth()?.refreshToken).toBe("previous");
  expect(await bootstrapAuth(true)).toBe("authenticated");
});

it("accepts explicit no-cloud configuration but rejects malformed session responses", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({ success: true, data: { configured: false, authenticated: false } }))
    .mockResolvedValueOnce(Response.json({ success: true, data: {} }));
  vi.stubGlobal("fetch", fetch);
  const { bootstrapAuth } = await import("./auth");
  expect(await bootstrapAuth()).toBe("no-cloud");
  await expect(bootstrapAuth(true)).rejects.toThrow("登录状态");
});

it.each([200, 401, 403])("ignores a stale refresh response (%i) after switching accounts", async (status) => {
  const { setAuth, getAuth, refreshAuth } = await import("./auth");
  const next = { accessToken: "next", refreshToken: "another", expiresAt: Date.now() + 30_000, user: { id: "2", username: "two" } };
  const first = { ...next, refreshToken: "original", user: { id: "1", username: "one" } };
  setAuth(first);
  const send = vi.fn(async () => Response.json({ success: status === 200, data: {
    access_token: "renewed", refresh_token: "rotated", user: first.user,
  } }, { status }));
  vi.stubGlobal("fetch", send);
  const pending = refreshAuth();
  setAuth(next);
  await expect(pending).resolves.toBeNull();
  expect(getAuth()).toEqual(next);
  expect(send).toHaveBeenCalledTimes(1);
});

it("coalesces only within a session and keeps an old refresh from signing a logged-out user back in", async () => {
  const { setAuth, clearAuth, getAuth, refreshAuth } = await import("./auth");
  const first = { accessToken: "one", refreshToken: "old", expiresAt: Date.now() - 1, user: { id: "1", username: "one" } };
  const second = { ...first, refreshToken: "other", user: { id: "2", username: "two" } };
  const renewed = (user: typeof first.user) => Response.json({
    success: true, data: { access_token: "renewed", refresh_token: "next-" + user.id, user },
  });
  const send = vi.fn().mockResolvedValueOnce(renewed(first.user)).mockResolvedValueOnce(renewed(second.user))
    .mockResolvedValueOnce(renewed(second.user));
  vi.stubGlobal("fetch", send);
  setAuth(first);
  const stale = refreshAuth();
  setAuth(second);
  const active = Promise.all([refreshAuth(), refreshAuth()]);
  expect(await stale).toBeNull();
  expect((await active).map((session) => session?.user)).toEqual([second.user, second.user]);
  expect(getAuth()?.refreshToken).toBe("next-2");
  expect(send).toHaveBeenCalledTimes(2);
  const last = refreshAuth();
  clearAuth();
  expect(await last).toBeNull();
  expect(getAuth()).toBeNull();
});
