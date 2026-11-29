/** 连接器状态文案与轮询终止条件。 */
import { describe, expect, it } from "vitest";

import type { GitHubStatus } from "../api/types";
import {
  GITHUB_POLL_CANCELLED_MESSAGE,
  GITHUB_POLL_TIMEOUT_MESSAGE,
  githubStatusLabel,
  shouldStopGitHubPolling,
  shouldTimeOutGitHubPolling,
} from "./githubConnect";

function status(overrides: Partial<GitHubStatus> = {}): GitHubStatus {
  return {
    logged_in: false,
    login: null,
    name: null,
    avatar_url: null,
    scopes: null,
    token_kind: null,
    updated_at: null,
    ...overrides,
  };
}

describe("githubStatusLabel", () => {
  it("未连接与空状态", () => {
    expect(githubStatusLabel(null)).toBe("未连接");
    expect(githubStatusLabel(status())).toBe("未连接");
  });

  it("已连接展示 login 与名字", () => {
    expect(githubStatusLabel(status({ logged_in: true, login: "qiuli55" }))).toBe("@qiuli55");
    expect(
      githubStatusLabel(status({ logged_in: true, login: "qiuli55", name: "Qiuli" })),
    ).toBe("@qiuli55（Qiuli）");
    expect(
      githubStatusLabel(status({ logged_in: true, login: "qiuli55", name: "qiuli55" })),
    ).toBe("@qiuli55");
  });
});

describe("shouldStopGitHubPolling", () => {
  it("只有已连接才停止", () => {
    expect(shouldStopGitHubPolling(null)).toBe(false);
    expect(shouldStopGitHubPolling(status())).toBe(false);
    expect(shouldStopGitHubPolling(status({ logged_in: true }))).toBe(true);
  });
});

describe("shouldTimeOutGitHubPolling", () => {
  it("轮询次数用尽才算超时", () => {
    expect(shouldTimeOutGitHubPolling(0, 90)).toBe(false);
    expect(shouldTimeOutGitHubPolling(89, 90)).toBe(false);
    expect(shouldTimeOutGitHubPolling(90, 90)).toBe(true);
    expect(shouldTimeOutGitHubPolling(91, 90)).toBe(true);
  });
});

describe("等待授权终态文案", () => {
  it("超时与取消都有中文提示", () => {
    expect(GITHUB_POLL_TIMEOUT_MESSAGE).toContain("超时");
    expect(GITHUB_POLL_CANCELLED_MESSAGE).toContain("取消");
  });
});
