// @vitest-environment jsdom
/**
 * AgentConnectorsCard：授权 URL 白名单与权限模式提示。
 *
 * 组件只负责展示与打开后端返回的官方授权链接；这里验证：
 * - 合法官方链接渲染成可点击的 <a>；
 * - userinfo / 过宽 Google 子域等非法链接不渲染可打开链接，但保留原 URL 文本；
 * - 页面明确说明 Cursor / Antigravity 只能以「免审核」模式启动。
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { McpConnector } from "../api/types";

const mocks = vi.hoisted(() => ({
  listMcpConnectors: vi.fn(),
  startAgentLogin: vi.fn(),
}));

vi.mock("../api/client", () => ({ api: mocks }));
vi.mock("../app/toast", () => ({ toast: vi.fn() }));

import { AgentConnectorsCard } from "./AgentConnectorsCard";
import { AGENT_PERMISSION_NOTICE } from "../utils/agentLinks";

function connector(id: "cursor" | "antigravity", status = "disconnected"): McpConnector {
  return {
    id,
    name: id === "cursor" ? "Cursor" : "谷歌 / Antigravity",
    kind: "builtin",
    status,
    description: "",
    available: true,
    url: null,
    tools: [],
    account: null,
    error: null,
    featured: false,
    action: "",
  };
}

function loginSession(url: string) {
  return {
    login_id: "login-1",
    status: "success",
    url,
    message: "",
    needs_code: false,
    expires_in: 600,
  };
}

beforeEach(() => {
  mocks.listMcpConnectors.mockResolvedValue({
    items: [connector("cursor"), connector("antigravity")],
  });
  mocks.startAgentLogin.mockReset();
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("AgentConnectorsCard 授权链接", () => {
  it("官方 https 链接渲染成可打开链接", async () => {
    mocks.startAgentLogin.mockResolvedValue(
      loginSession("https://cursor.com/loginDeepControl?challenge=abc"),
    );
    render(<AgentConnectorsCard onChanged={() => {}} />);

    fireEvent.click(await screen.findByText("连接 Cursor"));

    const link = await screen.findByRole("link", { name: "打开官方授权页" });
    expect(link.getAttribute("href")).toBe(
      "https://cursor.com/loginDeepControl?challenge=abc",
    );
  });

  it("userinfo 绕过的链接不作为可打开链接，并保留原 URL 文本", async () => {
    const bypass = "https://cursor.com:443@example.invalid/login";
    mocks.startAgentLogin.mockResolvedValue(loginSession(bypass));
    render(<AgentConnectorsCard onChanged={() => {}} />);

    fireEvent.click(await screen.findByText("连接 Cursor"));

    expect(await screen.findByText(/授权链接不是官方地址，已拒绝打开/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: "打开官方授权页" })).toBeNull();
    expect(screen.getByText(new RegExp(bypass.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")))).toBeTruthy();
    expect(screen.getByText(new RegExp(bypass.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))).textContent).toContain(
      bypass,
    );
  });

  it("Antigravity 拒绝过宽的 google.com 子域", async () => {
    mocks.startAgentLogin.mockResolvedValue(
      loginSession("https://sites.google.com/evil-page"),
    );
    render(<AgentConnectorsCard onChanged={() => {}} />);

    fireEvent.click(await screen.findByText("连接谷歌 / Antigravity"));

    expect(await screen.findByText(/授权链接不是官方地址，已拒绝打开/)).toBeTruthy();
    expect(screen.queryByRole("link", { name: "打开官方授权页" })).toBeNull();
  });

  it("页面明确说明只有免审核模式可以启动", async () => {
    render(<AgentConnectorsCard onChanged={() => {}} />);
    expect(await screen.findByText(AGENT_PERMISSION_NOTICE)).toBeTruthy();
    expect(AGENT_PERMISSION_NOTICE).toContain("免审核");
    expect(AGENT_PERMISSION_NOTICE).toContain("只读");
  });
});
