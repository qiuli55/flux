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
      getAssistantSettings: vi.fn(),
      updateAssistantSettings: vi.fn(),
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
    },
  };
});
vi.mock("../app/toast", () => ({ toast: vi.fn() }));

beforeEach(() => {
  localStorage.clear();
  resetPrefs();
  vi.mocked(api.getWorkspaceRoot).mockResolvedValue({ root: "/workspace" });
  vi.mocked(api.getAssistantSettings).mockResolvedValue({
    preferences: {
      source: "anthropic",
      model: "claude-sonnet",
      task_agent_id: "agent-1",
      task_model: "task-model",
      task_key_id: "key-1",
      running_message_strategy: "queue",
    },
  });
  vi.mocked(api.scanInstallations).mockResolvedValue([]);
  vi.mocked(api.listInstallations).mockResolvedValue([]);
  vi.mocked(api.getCodexAccount).mockResolvedValue({ logged_in: false });
  vi.mocked(api.getClaudeAccount).mockResolvedValue({ logged_in: false });
  vi.mocked(api.listApiKeys).mockResolvedValue([]);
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

it("saves the account-level running-message strategy without dropping other preferences", async () => {
  vi.mocked(api.updateAssistantSettings).mockImplementation(async (preferences) => ({ preferences }));
  renderAgentTab();
  fireEvent.click(await screen.findByRole("button", { name: "软插队" }));

  await waitFor(() => expect(api.updateAssistantSettings).toHaveBeenCalledWith({
    source: "anthropic",
    model: "claude-sonnet",
    task_agent_id: "agent-1",
    task_model: "task-model",
    task_key_id: "key-1",
    running_message_strategy: "soft_priority",
  }));
  const stored = JSON.parse(localStorage.getItem("flux.fx.prefs") ?? "{}");
  expect(stored.runningMessageStrategy).toBe("soft_priority");
});

it("rolls back the cached running-message strategy when account synchronization fails", async () => {
  vi.mocked(api.updateAssistantSettings).mockRejectedValue(new Error("offline"));
  renderAgentTab();
  fireEvent.click(await screen.findByRole("button", { name: "软插队" }));

  await waitFor(() => expect(api.updateAssistantSettings).toHaveBeenCalled());
  await waitFor(() => {
    const stored = JSON.parse(localStorage.getItem("flux.fx.prefs") ?? "{}");
    expect(stored.runningMessageStrategy).toBe("queue");
  });
  expect(screen.getByRole("button", { name: "排队发送", pressed: true })).toBeTruthy();
});

it("deep-links between execution-agent cards and the key vault", async () => {
  renderAgentTab();
  await waitFor(() => expect(api.scanInstallations).toHaveBeenCalled());
  fireEvent.click((await screen.findAllByRole("button", { name: "密钥与供应商" }))[0]!);
  expect(await screen.findByRole("button", { name: "返回执行 Agent" })).toBeTruthy();
});
