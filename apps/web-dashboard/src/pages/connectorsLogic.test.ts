import { describe, expect, it } from "vitest";

import type { McpConnector } from "../api/types";
import {
  actionLabel,
  connectorAction,
  groupConnectors,
  isSafeAuthorizationUrl,
  manualEntryAllowed,
  statusText,
} from "./connectorsLogic";

function item(overrides: Partial<McpConnector>): McpConnector {
  return {
    id: "notion",
    name: "Notion",
    kind: "builtin",
    status: "disconnected",
    description: "读取与更新 Notion 工作区中的页面和数据库",
    available: true,
    url: "https://mcp.notion.com/mcp",
    tools: [],
    ...overrides,
  };
}

describe("groupConnectors", () => {
  it("分区包含不可用项，并保留原因", () => {
    const figma = item({
      id: "figma",
      name: "Figma",
      status: "unavailable",
      available: false,
      error: "官方 MCP 目录未获准",
    });
    const groups = groupConnectors([item({}), figma], "");
    expect(groups.available.map((entry) => entry.id)).toEqual(["notion"]);
    expect(groups.unavailable.map((entry) => entry.id)).toEqual(["figma"]);
    expect(statusText(figma)).toContain("未获准");
  });

  it("搜索按名称与 URL 过滤", () => {
    const groups = groupConnectors(
      [item({}), item({ id: "linear", name: "Linear", url: "https://mcp.linear.app/mcp" })],
      "linear",
    );
    expect(groups.available.map((entry) => entry.id)).toEqual(["linear"]);
  });
});

describe("connectorAction", () => {
  it("不可用项没有任何连接动作", () => {
    const figma = item({ id: "figma", status: "unavailable", available: false });
    expect(connectorAction(figma)).toBe("none");
    expect(actionLabel(connectorAction(figma), figma)).toBe("");
  });

  it("OAuth 目录项走 oauth，公开自定义走 probe", () => {
    expect(connectorAction(item({ auth_mode: "dcr" }))).toBe("oauth");
    expect(connectorAction(item({ id: "gmail", auth_mode: "preregistered" }))).toBe("oauth");
    expect(
      connectorAction(
        item({ id: "mine", kind: "custom", auth_mode: "none", url: "https://example.com/mcp" }),
      ),
    ).toBe("probe");
  });

  it("GitHub 保持既有非 MCP 入口，不在 Web 发起连接", () => {
    const github = item({ id: "github", action: "github", description: "读写仓库" });
    expect(connectorAction(github)).toBe("github");
  });

  it("手动令牌只在后端允许且未连接时出现", () => {
    const manual = item({ status: "needs_auth", manual_token_allowed: true, auth_mode: "oauth" });
    expect(manualEntryAllowed(manual)).toBe(true);
    expect(connectorAction(manual)).toBe("manual");
    expect(manualEntryAllowed(item({ status: "connected", manual_token_allowed: true }))).toBe(false);
    expect(manualEntryAllowed(item({ status: "needs_auth", manual_token_allowed: false }))).toBe(false);
  });

  it("缺应用凭据的 Google/Slack 不提供连接动作", () => {
    const gmail = item({
      id: "gmail",
      status: "unavailable",
      available: false,
      error: "Flux 尚未配置该服务的应用凭据，暂无法连接",
    });
    expect(connectorAction(gmail)).toBe("none");
    expect(statusText(gmail)).toContain("应用凭据");
  });
});

describe("isSafeAuthorizationUrl", () => {
  it("只允许 https 授权地址", () => {
    expect(isSafeAuthorizationUrl("https://auth.example/authorize?state=x")).toBe(true);
    expect(isSafeAuthorizationUrl("  https://auth.example/authorize  ")).toBe(true);
  });

  it("拒绝 http、file、javascript 与空值", () => {
    expect(isSafeAuthorizationUrl("http://auth.example/authorize")).toBe(false);
    expect(isSafeAuthorizationUrl("file:///etc/passwd")).toBe(false);
    expect(isSafeAuthorizationUrl("javascript:alert(1)")).toBe(false);
    expect(isSafeAuthorizationUrl("")).toBe(false);
    expect(isSafeAuthorizationUrl(null)).toBe(false);
    expect(isSafeAuthorizationUrl("not a url")).toBe(false);
  });
});
