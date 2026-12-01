// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { api } from "../../api/client";
import type { AgentHandle, DshRun, DshStatus } from "../../api/types";
import { AgentChatPanel } from "./AgentChatPanel";

vi.mock("../../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/client")>();
  return {
    ...original,
    ApiError: original.ApiError,
    api: {
      getDshModels: vi.fn(),
      getThinkingCapability: vi.fn(),
      startDshRun: vi.fn(),
      getDshRun: vi.fn(),
      interruptDshRun: vi.fn(),
    },
  };
});

const DSH: DshStatus = {
  enabled: true,
  home: "/tmp/dsh-home",
  workspace: "/tmp/dsh-workspace",
  provider: "deepseek",
  model: "deepseek-chat",
  mcp: {
    enabled: false,
    url: "",
    server_name: "",
    agent_name: "",
    agent_id: "",
  },
};

/** 档案写的是 codex，但单 Agent 对话仍走内置 DSH。 */
const CODEX_AGENT: AgentHandle = {
  id: "agent-codex",
  state: "idle",
  execution_count: 0,
  last_error: null,
  spec: {
    name: "Codex 执行者",
    role: "executor",
    model_provider: "openai",
    model_name: "gpt-5-codex",
    description: "",
    skills: [],
    tools: [],
    permissions: [],
    runtime: "codex",
    models: ["gpt-5-codex"],
  },
  task_id: null,
};

const RUN: DshRun = {
  run_id: "run-1",
  session_id: "session-1",
  instruction: "改一下",
  status: "completed",
  final_response: "已完成",
  finish_reason: "stop",
  error: null,
  events: [],
  started_at: null,
  finished_at: null,
  duration_seconds: 0.1,
  cancel_requested: false,
  pid: null,
  pgid: null,
  timeout_kind: null,
  agent_id: null,
  task_id: null,
  permission_mode: "normal",
  thinking_level: "none",
  last_state_change_at: null,
};

function renderPanel(overrides: Partial<Parameters<typeof AgentChatPanel>[0]> = {}) {
  return render(
    <AgentChatPanel
      storageKey="flux.test.agent"
      dsh={DSH}
      emptyNote="还没有对话"
      placeholder="输入指令"
      composeHint="测试提示"
      {...overrides}
    />,
  );
}

beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(api.getDshModels).mockResolvedValue({
    models: ["deepseek-chat"],
    model: "deepseek-chat",
    key_models: [],
  });
  vi.mocked(api.startDshRun).mockResolvedValue(RUN);
  vi.mocked(api.getDshRun).mockResolvedValue(RUN);
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  window.localStorage.clear();
});

it("disables the thinking selector and explains the chat still uses built-in DSH", async () => {
  renderPanel();
  await waitFor(() => expect(api.getDshModels).toHaveBeenCalled());

  expect((screen.getByLabelText("思考档位") as HTMLSelectElement).disabled).toBe(true);
  expect(screen.getByRole("note").textContent).toBe(
    "当前对话仍走内置 DSH，思考档位暂不可用",
  );
});

it("stays disabled for a codex agent and never presents codex levels as active", async () => {
  const onAgentChange = vi.fn();
  renderPanel({
    agentId: CODEX_AGENT.id,
    agents: [CODEX_AGENT],
    onAgentChange,
  });
  await waitFor(() => expect(api.getDshModels).toHaveBeenCalled());

  // 第一个下拉是「执行 Agent」，其后才是模型 / 思考 / 权限。
  const agentSelect = screen.getAllByRole("combobox")[0] as HTMLSelectElement;
  expect(agentSelect.value).toBe(CODEX_AGENT.id);

  const select = screen.getByLabelText("思考档位") as HTMLSelectElement;
  expect(select.disabled).toBe(true);
  expect(screen.getByRole("note").textContent).toBe(
    "当前对话仍走内置 DSH，思考档位暂不可用",
  );
  // 四个档位仍在列表里，但全部不可选，不会被当成 Codex 能力已生效。
  expect([...select.options].map((option) => option.textContent)).toEqual([
    "关闭",
    "低",
    "中",
    "高",
  ]);
  for (const option of [...select.options]) {
    expect(option.disabled).toBe(true);
  }
  expect(screen.queryByText(/Codex 不支持/)).toBeNull();
});

it("does not query thinking capability, even for a non-DSH agent", async () => {
  renderPanel({
    agentId: CODEX_AGENT.id,
    agents: [CODEX_AGENT],
    onAgentChange: vi.fn(),
  });
  await waitFor(() => expect(api.getDshModels).toHaveBeenCalled());
  expect(api.getThinkingCapability).not.toHaveBeenCalled();
});

it("does not send a thinking level with the DSH run", async () => {
  window.localStorage.setItem("flux.test.agent.thinking", "high");
  renderPanel();
  await waitFor(() => expect(api.getDshModels).toHaveBeenCalled());

  fireEvent.change(screen.getByLabelText("Agent 指令"), {
    target: { value: "改一下" },
  });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(api.startDshRun).toHaveBeenCalled());

  expect(vi.mocked(api.startDshRun).mock.calls[0]?.[6]).toBeUndefined();
});
