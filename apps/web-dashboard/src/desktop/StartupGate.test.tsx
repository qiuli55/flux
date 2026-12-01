// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { StartupGate } from "./StartupGate";

afterEach(() => { cleanup(); delete window.fluxDesktop; });

function bridge() {
  let receive: ((state: { phase: "starting" | "ready" | "failed"; message: string; logs: string[]; dataDir: string }) => void) | undefined;
  const unsubscribe = vi.fn();
  window.fluxDesktop = {
    isDesktop: true, platform: "win32", getState: vi.fn().mockResolvedValue({ phase: "starting", message: "正在迁移数据库", logs: ["internal details"], dataDir: "private-data" }),
    onStateChanged: vi.fn((callback) => { receive = callback; return unsubscribe; }),
    restartBackend: vi.fn().mockResolvedValue(undefined), beginLogin: vi.fn(),
    showAppMenu: vi.fn(), setChromeTheme: vi.fn(), chooseWorkspaceRoot: vi.fn(), onWorkspaceChanged: vi.fn(),
  };
  return { native: window.fluxDesktop, unsubscribe, send: async (phase: "starting" | "ready" | "failed") => act(async () => receive?.({ phase, message: "服务连接失败", logs: ["internal details"], dataDir: "private-data" })) };
}

it("shows quiet branding without mounting auth/workspace while the backend starts", async () => {
  const native = bridge();
  const result = render(<StartupGate><p>workspace</p></StartupGate>);
  await waitFor(() => expect(native.native.getState).toHaveBeenCalledOnce());
  expect(screen.getByRole("status", { name: "Flux" })).toBeTruthy();
  expect(document.body.textContent).not.toMatch(/正在|迁移|private-data|internal details/);
  expect(screen.queryByText("workspace")).toBeNull();
  await native.send("ready");
  expect(screen.getByText("workspace")).toBeTruthy();
  await native.send("failed");
  expect(screen.getByText("workspace")).toBeTruthy();
  result.unmount();
  expect(native.unsubscribe).toHaveBeenCalledOnce();
});

it("offers retry and expandable diagnostics on real startup failure", async () => {
  const native = bridge();
  render(<StartupGate><p>workspace</p></StartupGate>);
  await native.send("failed");
  expect(screen.getByRole("alert").textContent).toContain("服务连接失败");
  fireEvent.click(screen.getByRole("button", { name: "再试一次" }));
  await waitFor(() => expect(native.native.restartBackend).toHaveBeenCalledOnce());
  await native.send("starting");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(document.body.textContent).not.toContain("internal details");
});

it("does not gate ordinary Web mode", () => {
  render(<StartupGate><p>workspace</p></StartupGate>);
  expect(screen.getByText("workspace")).toBeTruthy();
});

it("does not overwrite a ready event with an older initial snapshot", async () => {
  const native = bridge();
  let resolveState: (value: Awaited<ReturnType<typeof native.native.getState>>) => void = () => undefined;
  vi.mocked(native.native.getState).mockImplementation(() => new Promise((resolve) => { resolveState = resolve; }));
  render(<StartupGate><p>workspace</p></StartupGate>);
  await native.send("ready");
  await act(async () => resolveState({ phase: "starting", message: "old", logs: [], dataDir: "" }));
  expect(screen.getByText("workspace")).toBeTruthy();
});
