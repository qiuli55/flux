// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { clearAuth, setAuth } from "../../api/auth";
import { streamTaskEvents } from "../../api/taskEvents";
import { useTaskStream } from "./useTaskStream";

vi.mock("../../api/taskEvents", () => ({ streamTaskEvents: vi.fn() }));

afterEach(() => { cleanup(); clearAuth(); vi.useRealTimers(); vi.clearAllMocks(); });

it("allows normal reconnects but stops a scheduled reconnect after the owner changes", async () => {
  vi.useFakeTimers();
  const signIn = (id: string) => setAuth({
    accessToken: id, refreshToken: "r-" + id, expiresAt: Date.now() + 60_000, user: { id, username: id },
  });
  signIn("first");
  vi.mocked(streamTaskEvents).mockResolvedValue(undefined);
  renderHook(() => useTaskStream("task"));
  await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
  expect(streamTaskEvents).toHaveBeenCalledTimes(2);
  signIn("second");
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  expect(streamTaskEvents).toHaveBeenCalledTimes(2);
});
