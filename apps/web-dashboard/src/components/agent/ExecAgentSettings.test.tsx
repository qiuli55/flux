// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, api } from "../../api/client";
import type { Installation, RuntimeInventory, RuntimeInventoryItem } from "../../api/types";
import { ExecAgentSettings } from "./ExecAgentSettings";

vi.mock("../../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/client")>();
  return {
    ...original,
    ApiError: original.ApiError,
    api: {
      scanInstallations: vi.fn(),
      listInstallations: vi.fn(),
      runtimeInventory: vi.fn(),
      connectInstallation: vi.fn(),
      removeInstallation: vi.fn(),
      installAgent: vi.fn(),
      upgradeAgent: vi.fn(),
      uninstallAgent: vi.fn(),
      getAgentLifecycleJob: vi.fn(),
      subscriptionProfiles: vi.fn().mockResolvedValue([]),
      createSubscriptionProfile: vi.fn(),
      getCodexAccount: vi.fn(),
      startCodexLogin: vi.fn(),
      getCodexLogin: vi.fn(),
      logoutCodex: vi.fn(),
      getClaudeAccount: vi.fn(),
      startClaudeLogin: vi.fn(),
      getClaudeLogin: vi.fn(),
      submitClaudeCode: vi.fn(),
      logoutClaude: vi.fn(),
      listAgentCapabilities: vi.fn(),
      updateAgentCapability: vi.fn(),
      applyAllAgentCapabilities: vi.fn(),
      listTasks: vi.fn(),
      listAgents: vi.fn(),
    },
  };
});
vi.mock("../../app/toast", () => ({ toast: vi.fn() }));

const ROWS: Installation[] = [
  {
    id: "1",
    name: "codex",
    adapter: "codex",
    status: "NOT_INSTALLED",
    executable: "codex",
    path: null,
    version: null,
    source: "path",
    auth_status: "missing",
    capabilities: [],
    detail: {},
  },
  {
    id: "2",
    name: "opencode",
    adapter: "opencode",
    status: "VERIFIED",
    executable: "opencode",
    path: "/usr/bin/opencode",
    version: "1.18.29",
    source: "path",
    auth_status: "ok",
    capabilities: [],
    detail: {},
  },
  {
    id: "3",
    name: "claude-code",
    adapter: "claude-code",
    status: "READY",
    executable: "claude",
    path: "/usr/bin/claude",
    version: "2.1.323",
    source: "path",
    auth_status: "ok",
    capabilities: [],
    detail: {},
  },
];

function runtimeItem(
  runtime_id: string,
  overrides: Partial<RuntimeInventoryItem> = {},
): RuntimeInventoryItem {
  return {
    runtime_id,
    management: "external",
    execution_backend: "legacy_cli",
    runtime_state: "missing",
    auth_state: "unknown",
    active_release_id: null,
    sdk_version: null,
    adapter_version: null,
    generation: 0,
    catalog_state: "unconfigured",
    update_state: "unknown",
    checked_at: "2026-12-19T00:00:00Z",
    last_execution_at: null,
    last_execution_version: null,
    allowed_actions: [],
    reason_codes: ["catalog_unconfigured"],
    cli_version: null,
    cli_path: null,
    recommended_release_id: null,
    ...overrides,
  };
}

const INVENTORY: RuntimeInventory = {
  node_id: "test-node",
  manager_api: 1,
  catalog_state: "unconfigured",
  catalog_revision: 0,
  checked_at: "2026-12-19T00:00:00Z",
  items: [
    runtimeItem("codex"),
    runtimeItem("opencode", {
      runtime_state: "ready",
      cli_version: "1.18.29",
      cli_path: "/usr/bin/opencode",
    }),
    runtimeItem("claude-code", {
      runtime_state: "ready",
      cli_version: "2.1.323",
      cli_path: "/usr/bin/claude",
    }),
    runtimeItem("dsh", {
      management: "bundled",
      execution_backend: "dsh",
      runtime_state: "ready",
    }),
  ],
};

const CAPABILITIES = ["codex", "opencode", "claude-code", "dsh"].map((agent) => ({
  agent,
  report_progress: false,
  pop_choices: true,
  builtin_browser: false,
  desktop_control: false,
  create_automations: false,
  desktop_control_available: false,
  desktop_control_reason: "需要电脑：桌面控制只在本机 Electron 桌面进程在线时可用。",
}));

const runningJob = {
  job_id: "job-1",
  agent: "codex",
  action: "install" as const,
  source: "官方安装脚本",
  command: "install",
  status: "running" as const,
  logs: ["$ install"],
  error: "",
  exit_code: null,
  started_at: 0,
  finished_at: null,
  settled: false,
};

beforeEach(() => {
  vi.mocked(api.scanInstallations).mockResolvedValue(ROWS);
  vi.mocked(api.listInstallations).mockResolvedValue(ROWS);
  vi.mocked(api.runtimeInventory).mockResolvedValue(INVENTORY);
  vi.mocked(api.subscriptionProfiles).mockResolvedValue([]);
  vi.mocked(api.getCodexAccount).mockResolvedValue({ logged_in: false });
  vi.mocked(api.getClaudeAccount).mockResolvedValue({ logged_in: false });
  vi.mocked(api.listAgentCapabilities).mockResolvedValue(CAPABILITIES);
  vi.mocked(api.listTasks).mockResolvedValue([]);
  vi.mocked(api.listAgents).mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  delete (window as unknown as { fluxDesktop?: unknown }).fluxDesktop;
});

function asDesktop() {
  (window as unknown as { fluxDesktop?: unknown }).fluxDesktop = {
    isDesktop: true,
    platform: "linux",
  };
}

it("shows the three installation states and the built-in runtime note", async () => {
  delete (window as unknown as { fluxDesktop?: unknown }).fluxDesktop;
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  expect(await screen.findByText("运行时缺失")).toBeTruthy();
  expect(screen.getAllByText("运行时就绪").length).toBeGreaterThan(0);
  expect(screen.getByText(/内置运行时，无需安装/)).toBeTruthy();
});

it("hides install controls on Web and explains desktop-only actions", async () => {
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "安装" })).toBeNull();
  expect(screen.queryByRole("button", { name: "升级 CLI" })).toBeNull();
  expect(screen.queryByRole("button", { name: "卸载" })).toBeNull();
  expect(screen.getAllByText("请在桌面端安装").length).toBeGreaterThan(0);
});

it("shows official installer buttons on desktop", async () => {
  asDesktop();
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  expect(await screen.findByRole("button", { name: "安装" })).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "升级 CLI" }).length).toBeGreaterThan(0);
  expect(screen.getAllByRole("button", { name: "卸载" }).length).toBeGreaterThan(0);
});

it("uses sdk readiness instead of a stale ready cli installation", async () => {
  asDesktop();
  vi.mocked(api.scanInstallations).mockResolvedValue(
    ROWS.map((row) =>
      row.name === "codex"
        ? { ...row, status: "READY", path: "/usr/local/bin/codex", version: "9.9.9" }
        : row,
    ),
  );
  vi.mocked(api.runtimeInventory).mockResolvedValue({
    ...INVENTORY,
    items: INVENTORY.items.map((item) =>
      item.runtime_id === "codex"
        ? runtimeItem("codex", {
            execution_backend: "sdk",
            runtime_state: "missing",
            cli_version: "9.9.9",
            cli_path: "/usr/local/bin/codex",
            reason_codes: ["frozen_without_worker"],
          })
        : item,
    ),
  });

  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);

  expect(await screen.findByText("运行时缺失")).toBeTruthy();
  expect(screen.getByText(/官方 SDK · SDK 版本未知/)).toBeTruthy();
  expect(screen.getByText(/CLI 诊断版本 9.9.9/)).toBeTruthy();
  const codexCard = screen.getByText("Codex").closest(".card") as HTMLElement;
  expect(within(codexCard).queryByRole("button", { name: "升级 CLI" })).toBeNull();
  expect(within(codexCard).getByRole("button", { name: "取消接入" })).toBeTruthy();
});

it("falls back to cli status when an older node has no runtime inventory", async () => {
  vi.mocked(api.runtimeInventory).mockRejectedValue(
    new ApiError("not found", "not_found", 404),
  );
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);

  expect(await screen.findByText(/当前节点尚未提供运行时版本管理/)).toBeTruthy();
  expect(screen.getByText("未安装")).toBeTruthy();
  expect(screen.getAllByText("已接入").length).toBeGreaterThan(0);
});

it("cancel-connect removes the registration without uninstalling", async () => {
  vi.mocked(api.removeInstallation).mockResolvedValue({ agent: "claude-code", removed: true });
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  fireEvent.click(await screen.findByRole("button", { name: "取消接入" }));
  await waitFor(() => expect(api.removeInstallation).toHaveBeenCalledWith("claude-code"));
  expect(api.uninstallAgent).not.toHaveBeenCalled();
});

it("uninstall requires an explicit confirmation", async () => {
  asDesktop();
  vi.mocked(api.uninstallAgent).mockResolvedValue({ ...runningJob, action: "uninstall" });
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  fireEvent.click((await screen.findAllByRole("button", { name: "卸载" }))[0]!);
  expect(screen.getByText(/卸载成功后会重新扫描并清除/)).toBeTruthy();
  expect(api.uninstallAgent).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "确认卸载" }));
  await waitFor(() => expect(api.uninstallAgent).toHaveBeenCalled());
});

it("reaches the official subscription login from the agent card", async () => {
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  fireEvent.click(await screen.findByRole("button", { name: "登录 ChatGPT 账号" }));
  expect(await screen.findByText("登录 ChatGPT（Codex 订阅）")).toBeTruthy();
  await waitFor(() => expect(api.getCodexAccount).toHaveBeenCalled());
});

it("links the agent cards to the key vault", async () => {
  const onOpenKeyVault = vi.fn();
  render(<ExecAgentSettings onOpenKeyVault={onOpenKeyVault} />);
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  fireEvent.click((await screen.findAllByRole("button", { name: "密钥与供应商" }))[0]!);
  expect(onOpenKeyVault).toHaveBeenCalled();
});

it("persists the five capability switches per agent and explains desktop readiness", async () => {
  vi.mocked(api.updateAgentCapability).mockImplementation(async (agent, body) => ({
    ...CAPABILITIES.find((row) => row.agent === agent)!,
    ...body,
  }));
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.listAgentCapabilities).toHaveBeenCalled());

  expect(screen.getAllByText("实时汇报进度").length).toBeGreaterThan(0);
  expect(screen.getAllByText("弹选择题").length).toBeGreaterThan(0);
  expect(screen.getAllByText("操作内置浏览器").length).toBeGreaterThan(0);
  // 内置浏览器已接通：说明桌面端可用（Web 上需要电脑）、独立会话、关闭后立即停止/拒绝。
  expect(
    screen.getAllByText(
      /仅桌面端可用（Web 上需要电脑）：Agent 在独立的内置浏览器会话中阅读和操作页面；关闭后立即停止并拒绝后续浏览器操作。/,
    ).length,
  ).toBeGreaterThan(0);
  expect(screen.getAllByText("创建定时任务").length).toBeGreaterThan(0);
  expect(screen.getAllByText("仅桌面可用").length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole("switch", { name: "codex 实时汇报进度" }));
  await waitFor(() =>
    expect(api.updateAgentCapability).toHaveBeenCalledWith("codex", {
      report_progress: true,
    }),
  );
});

it("explains desktop control with the real capability instead of an unready placeholder", async () => {
  vi.mocked(api.listAgentCapabilities).mockResolvedValue(
    CAPABILITIES.map((row) =>
      row.agent === "dsh" ? { ...row, desktop_control: true } : row,
    ),
  );
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.listAgentCapabilities).toHaveBeenCalled());
  expect((await screen.findAllByText(/需要电脑/)).length).toBeGreaterThan(0);
  expect(screen.queryByText(/尚未就绪/)).toBeNull();
});

it("turning the browser switch off reports an immediate stop", async () => {
  vi.mocked(api.listAgentCapabilities).mockResolvedValue(
    CAPABILITIES.map((row) =>
      row.agent === "codex" ? { ...row, builtin_browser: true } : row,
    ),
  );
  vi.mocked(api.updateAgentCapability).mockResolvedValue({
    ...CAPABILITIES[0]!,
    builtin_browser: false,
  });
  const { toast } = await import("../../app/toast");
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  await waitFor(() => expect(api.listAgentCapabilities).toHaveBeenCalled());
  fireEvent.click(screen.getByRole("switch", { name: "codex 操作内置浏览器" }));
  await waitFor(() =>
    expect(api.updateAgentCapability).toHaveBeenCalledWith("codex", {
      builtin_browser: false,
    }),
  );
  await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringContaining("已立即停止")));
});

it("scopes new subscription authorization and resets the dialog on account switch", async () => {
  vi.mocked(api.createSubscriptionProfile).mockResolvedValueOnce({ id: "second", name: "工作", models: [], logged_in: false });
  vi.mocked(api.startCodexLogin).mockResolvedValueOnce({code: "TEMP-1234"});
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  fireEvent.click(await screen.findByRole("button", {name:"登录 ChatGPT 账号"}));
  fireEvent.change(await screen.findByLabelText("账号名称"), {target: {value:"工作"}});
  fireEvent.click(screen.getByRole("button", {name:"添加账号"}));
  await waitFor(() => expect(api.getCodexAccount).toHaveBeenCalledWith("second"));
  fireEvent.click(screen.getByRole("button", {name:"获取设备码"}));
  expect(await screen.findByText("TEMP-1234")).toBeTruthy();
  expect(api.startCodexLogin).toHaveBeenCalledWith("second");
  fireEvent.change(screen.getByLabelText("订阅账号"), {target:{value:""}});
  expect(screen.queryByText("TEMP-1234")).toBeNull();
});

it("logs out only the selected Claude profile", async () => {
  vi.mocked(api.subscriptionProfiles).mockResolvedValueOnce([
    { id: "work", name: "工作", models: ["sonnet"], logged_in: true },
  ]);
  vi.mocked(api.getClaudeAccount).mockImplementation(async profile => ({ logged_in: profile === "work" }));
  render(<ExecAgentSettings onOpenKeyVault={() => undefined} />);
  fireEvent.click(await screen.findByRole("button", { name: "登录 Claude 订阅" }));
  await screen.findByRole("option", { name: "工作" });
  fireEvent.change(screen.getByLabelText("订阅账号"), { target: { value: "work" } });
  fireEvent.click(await screen.findByRole("button", { name: "退出登录" }));
  await waitFor(() => expect(api.logoutClaude).toHaveBeenCalledWith("work"));
  expect(api.logoutClaude).toHaveBeenCalledTimes(1);
});
