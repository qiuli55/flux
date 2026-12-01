// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { bootstrapAuth } from "../api/auth";
import { AuthGate } from "../app/AuthGate";
import { DesktopStatus } from "./DesktopStatus";

vi.mock("../api/auth", () => ({ bootstrapAuth: vi.fn() }));

afterEach(() => { cleanup(); delete window.fluxDesktop; vi.resetAllMocks(); });

function bridge() {
  const value: NonNullable<Window["fluxDesktop"]> = {
    isDesktop: true, platform: "win32", beginLogin: vi.fn().mockResolvedValue(undefined),
    showAppMenu: vi.fn().mockResolvedValue(undefined), setChromeTheme: vi.fn().mockResolvedValue(undefined),
    chooseWorkspaceRoot: vi.fn().mockResolvedValue(null), onWorkspaceChanged: vi.fn(() => () => undefined),
    getState: vi.fn().mockResolvedValue({ phase: "ready", message: "connected", logs: [], dataDir: "test" }),
    restartBackend: vi.fn().mockResolvedValue(undefined), onStateChanged: vi.fn(() => () => undefined),
  };
  window.fluxDesktop = value;
  return value;
}

describe("desktop login", () => {
  it("opens the system-browser bridge and displays login errors", async () => {
    const native = bridge();
    vi.mocked(bootstrapAuth).mockResolvedValue("login-required");
    vi.mocked(native.beginLogin).mockRejectedValue(new Error("账号云暂不可用"));
    render(<AuthGate><p>workbench</p></AuthGate>);
    fireEvent.click(await screen.findByRole("button", { name: "在浏览器中登录" }));
    await screen.findByText("账号云暂不可用");
    expect(native.beginLogin).toHaveBeenCalledOnce();
    expect(screen.queryByText("workbench")).toBeNull();
  });

  it("keeps local browser mode usable when cloud login is not configured", async () => {
    vi.mocked(bootstrapAuth).mockResolvedValue("no-cloud");
    render(<AuthGate><p>workbench</p></AuthGate>);
    await screen.findByText("workbench");
    expect(screen.queryByRole("button", { name: "在浏览器中登录" })).toBeNull();
  });
});

it("desktop service banner follows crash/recovery events and unsubscribes", async () => {
  const native = bridge();
  let receive: Parameters<typeof native.onStateChanged>[0] | undefined;
  const unsubscribe = vi.fn();
  native.onStateChanged = (callback) => { receive = callback; return unsubscribe; };
  const result = render(<DesktopStatus />);
  await waitFor(() => expect(native.getState).toHaveBeenCalledOnce());
  await act(async () => { receive?.({ phase: "failed", message: "service crashed", logs: ["real failure"], dataDir: "test" }); });
  fireEvent.click(await screen.findByRole("button", { name: "重新连接" }));
  expect(native.restartBackend).toHaveBeenCalledOnce();
  await act(async () => { receive?.({ phase: "ready", message: "connected", logs: [], dataDir: "test" }); });
  expect(screen.queryByRole("status")).toBeNull();
  result.unmount();
  expect(unsubscribe).toHaveBeenCalledOnce();
});
