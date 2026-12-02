// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { api } from "../api/client";
import { resetPrefs } from "../shell/prefs";
import { SettingsPage } from "./SettingsPage";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return {
    ...original,
    ApiError: original.ApiError,
    api: {
      getWorkspaceRoot: vi.fn(),
      scanInstallations: vi.fn(),
      listInstallations: vi.fn(),
      connectInstallation: vi.fn(),
      removeInstallation: vi.fn(),
      installAgent: vi.fn(),
      upgradeAgent: vi.fn(),
      uninstallAgent: vi.fn(),
      getAgentLifecycleJob: vi.fn(),
      getCodexAccount: vi.fn(),
      startCodexLogin: vi.fn(),
      getCodexLogin: vi.fn(),
      logoutCodex: vi.fn(),
      getClaudeAccount: vi.fn(),
      startClaudeLogin: vi.fn(),
      getClaudeLogin: vi.fn(),
      submitClaudeCode: vi.fn(),
      logoutClaude: vi.fn(),
      listApiKeys: vi.fn(),
      phoneQueueStatus: vi.fn(),
      updatePhoneQueueSettings: vi.fn(),
      pollPhoneQueue: vi.fn(),
    },
  };
});
vi.mock("../app/toast", () => ({ toast: vi.fn() }));

beforeEach(() => {
  localStorage.clear();
  resetPrefs();
  vi.mocked(api.getWorkspaceRoot).mockResolvedValue({ root: "/workspace" });
  vi.mocked(api.scanInstallations).mockResolvedValue([]);
  vi.mocked(api.listInstallations).mockResolvedValue([]);
  vi.mocked(api.getCodexAccount).mockResolvedValue({ logged_in: false });
  vi.mocked(api.getClaudeAccount).mockResolvedValue({ logged_in: false });
  vi.mocked(api.listApiKeys).mockResolvedValue([]);
  vi.mocked(api.phoneQueueStatus).mockResolvedValue({
    enabled: true,
    running: true,
    has_credentials: true,
    device_id: "device-0001",
    phase: "idle",
    current: null,
    last_error: "",
    last_poll_at: "2026-12-02T00:00:00Z",
    next_poll_at: "2026-12-02T00:01:00Z",
    supported_kinds: ["create_doc", "create_page"],
    unsupported_kinds: ["organize", "create_design"],
  });
  vi.mocked(api.updatePhoneQueueSettings).mockImplementation((enabled: boolean) =>
    Promise.resolve({
      enabled,
      running: enabled,
      has_credentials: true,
      device_id: "device-0001",
      phase: enabled ? "idle" : "disabled",
      current: null,
      last_error: "",
      last_poll_at: null,
      next_poll_at: null,
      supported_kinds: ["create_doc", "create_page"],
      unsupported_kinds: ["organize", "create_design"],
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  delete (window as unknown as { fluxDesktop?: unknown }).fluxDesktop;
});

function renderAgentTab() {
  return render(
    <MemoryRouter initialEntries={["/settings?section=agent"]}>
      <SettingsPage />
    </MemoryRouter>,
  );
}

it("shows execution-agent cards with reachable login entries", async () => {
  renderAgentTab();
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  expect(await screen.findByText("登录 ChatGPT 账号")).toBeTruthy();
  expect(screen.getByText("登录 Claude 订阅")).toBeTruthy();
  expect(screen.getAllByText("密钥与供应商").length).toBeGreaterThan(0);
});

it("keeps the default permission mode on localStorage", async () => {
  renderAgentTab();
  expect(screen.getByRole("button", { name: "正常", pressed: true })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "完全访问" }));
  const stored = JSON.parse(localStorage.getItem("flux.fx.prefs") ?? "{}");
  expect(stored.permissionMode).toBe("full");
  expect(api.scanInstallations).toHaveBeenCalled();
});

it("deep-links between execution-agent cards and the key vault", async () => {
  renderAgentTab();
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  fireEvent.click((await screen.findAllByRole("button", { name: "密钥与供应商" }))[0]!);
  expect(await screen.findByRole("button", { name: "返回执行 Agent" })).toBeTruthy();
});

it("keeps the phone queue switch on by default and PUTs changes", async () => {
  renderAgentTab();
  const toggle = await screen.findByRole("switch", {
    name: "接受手机排队任务",
  });
  expect(toggle.getAttribute("aria-checked")).toBe("true");
  expect(await screen.findByText("文档、页面")).toBeTruthy();

  fireEvent.click(toggle);
  await waitFor(() =>
    expect(api.updatePhoneQueueSettings).toHaveBeenCalledWith(false),
  );
  expect(toggle.getAttribute("aria-checked")).toBe("false");
});

it("explains when device credentials are missing", async () => {
  vi.mocked(api.phoneQueueStatus).mockResolvedValue({
    enabled: true,
    running: false,
    has_credentials: false,
    device_id: "",
    phase: "no_credentials",
    current: null,
    last_error: "",
    last_poll_at: null,
    next_poll_at: null,
    supported_kinds: ["create_doc", "create_page"],
    unsupported_kinds: ["organize", "create_design"],
  });
  renderAgentTab();
  expect(await screen.findByText("未配置设备凭据")).toBeTruthy();
});
