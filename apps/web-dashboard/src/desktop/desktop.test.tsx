// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { bootstrapAuth, loginWithPassword } from "../api/auth";
import { AuthGate } from "../app/AuthGate";
import { DesktopStatus } from "./DesktopStatus";

vi.mock("../api/auth", () => ({
  bootstrapAuth: vi.fn(),
  loginWithPassword: vi.fn(),
  buildLoginUrl: () => "https://cloud.example.test/login",
  FLUX_AUTH_CHANGED: "flux:auth-changed",
  getAuth: () => null,
}));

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
    fireEvent.click(await screen.findByRole("button", { name: "使用 GitHub 登录" }));
    await screen.findByText("账号云暂不可用");
    expect(native.beginLogin).toHaveBeenCalledOnce();
    expect(native.beginLogin).toHaveBeenCalledWith("github");
    expect(screen.queryByText("workbench")).toBeNull();
  });

  it("keeps local browser mode usable when cloud login is not configured", async () => {
    vi.mocked(bootstrapAuth).mockResolvedValue("no-cloud");
    render(<AuthGate><p>workbench</p></AuthGate>);
    await screen.findByText("workbench");
    expect(screen.queryByRole("button", { name: "使用 GitHub 登录" })).toBeNull();
  });

  it("provides password login in Web and preserves the requested route", async () => {
    window.history.replaceState(null, "", "/ide?section=changes");
    vi.mocked(bootstrapAuth).mockResolvedValue("login-required");
    vi.mocked(loginWithPassword).mockResolvedValue({ accessToken: "test", refreshToken: "refresh", expiresAt: Date.now() + 60_000, user: null });
    render(<AuthGate><p>workbench</p></AuthGate>);
    fireEvent.change(await screen.findByLabelText("邮箱或用户名"), { target: { value: "member" } });
    fireEvent.change(screen.getByLabelText("密码", { exact: true }), { target: { value: "legacy" } });
    fireEvent.click(screen.getByRole("button", { name: "显示密码" }));
    expect(screen.getByLabelText("密码", { exact: true }).getAttribute("type")).toBe("text");
    fireEvent.submit(screen.getByRole("form", { name: "登录 Flux" }));
    await screen.findByText("workbench");
    expect(loginWithPassword).toHaveBeenCalledWith("member", "legacy");
    expect(window.location.pathname + window.location.search).toBe("/ide?section=changes");
  });

  it("blocks duplicate submits and keeps the identifier after a failed login", async () => {
    bridge(); vi.mocked(bootstrapAuth).mockResolvedValue("login-required");
    let reject: (reason: Error) => void = () => undefined;
    vi.mocked(loginWithPassword).mockImplementation(() => new Promise((_resolve, fail) => { reject = fail; }));
    render(<AuthGate><p>workbench</p></AuthGate>);
    const identifier = await screen.findByLabelText("邮箱或用户名") as HTMLInputElement;
    fireEvent.change(identifier, { target: { value: "member" } });
    fireEvent.change(screen.getByLabelText("密码", { exact: true }), { target: { value: "wrong" } });
    const form = screen.getByRole("form", { name: "登录 Flux" });
    fireEvent.submit(form); fireEvent.submit(form);
    expect(loginWithPassword).toHaveBeenCalledOnce();
    await act(async () => reject(new Error("账号或密码不正确")));
    expect(screen.getByRole("alert").textContent).toContain("账号或密码不正确");
    expect(identifier.value).toBe("member");
    expect(screen.queryByText("workbench")).toBeNull();
  });

  it("allows explicit retry after bootstrap failure", async () => {
    vi.mocked(bootstrapAuth).mockRejectedValueOnce(new Error("无法读取登录状态")).mockResolvedValueOnce("authenticated");
    render(<AuthGate><p>workbench</p></AuthGate>);
    fireEvent.click(await screen.findByRole("button", { name: "重新连接" }));
    await screen.findByText("workbench");
    expect(bootstrapAuth).toHaveBeenLastCalledWith(true);
  });

  it("keeps browser waiting and return paths available", async () => {
    const native = bridge(); vi.mocked(bootstrapAuth).mockResolvedValue("login-required");
    render(<AuthGate><p>workbench</p></AuthGate>);
    fireEvent.click(await screen.findByRole("button", { name: "使用 Google 登录" }));
    await screen.findByText("授权页面已打开。完成后会自动返回 Flux 并保持登录。");
    expect(native.beginLogin).toHaveBeenCalledWith("google");
    vi.mocked(bootstrapAuth).mockResolvedValue("authenticated");
    fireEvent.click(screen.getByRole("button", { name: "我已完成登录" }));
    await screen.findByText("workbench");
    expect(native.beginLogin).toHaveBeenCalledOnce();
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
