/** 连接器状态文案与轮询终止条件。 */
import { describe, expect, it } from "vitest";

import type { GitHubStatus } from "../api/types";
import { githubStatusLabel, shouldStopGitHubPolling } from "./githubConnect";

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
