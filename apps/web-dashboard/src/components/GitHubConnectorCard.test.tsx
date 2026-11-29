// @vitest-environment jsdom
/**
 * GitHubConnectorCard 组件级测试：轮询超时、主动取消、已连接后停止轮询。
 *
 * 只 mock `api`（startGitHubOAuth / githubStatus / logoutGitHub）与 `window.open`，
 * 不发起真实网络，也不打开真实窗口。
 */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { GitHubStatus } from "../api/types";
import { GITHUB_POLL_CANCELLED_MESSAGE, GITHUB_POLL_TIMEOUT_MESSAGE } from "../pages/githubConnect";
import { GitHubConnectorCard } from "./GitHubConnectorCard";

const mocks = vi.hoisted(() => ({
  githubStatus: vi.fn(),
  startGitHubOAuth: vi.fn(),
  logoutGitHub: vi.fn(),
}));

vi.mock("../api/client", () => ({
  api: {
    githubStatus: mocks.githubStatus,
    startGitHubOAuth: mocks.startGitHubOAuth,
    logoutGitHub: mocks.logoutGitHub,
  },
  ApiError: class ApiError extends Error {},
}));

const POLL_INTERVAL_MS = 2000;
const MAX_POLL_ATTEMPTS = 90;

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

function connectedStatus(): GitHubStatus {
  return status({ logged_in: true, login: "qiuli55", scopes: "repo" });
}

function fakePopup(): Window {
  return { close: vi.fn(), opener: {}, location: { href: "" } } as unknown as Window;
}

async function flush(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
  });
}

async function startConnecting(): Promise<void> {
  mocks.startGitHubOAuth.mockResolvedValue({
    state: "state-1",
    authorize_url: "https://github.com/login/oauth/authorize?client_id=x",
    redirect_uri: "https://flux.test/callback",
    expires_in: 600,
    oauth_ready: true,
  });
  fireEvent.click(screen.getByRole("button", { name: "连接 GitHub" }));
  await flush();
}

beforeEach(() => {
  vi.useFakeTimers();
  mocks.githubStatus.mockReset();
  mocks.startGitHubOAuth.mockReset();
  mocks.logoutGitHub.mockReset();
  mocks.githubStatus.mockResolvedValue(status());
  vi.spyOn(window, "open").mockReturnValue(fakePopup());
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("GitHubConnectorCard 轮询", () => {
  it("轮询达到上限仍未连接：展示超时文案并结束 busy", async () => {
    render(<GitHubConnectorCard />);
    await flush();

    await startConnecting();
    expect(screen.getByRole("button", { name: "取消等待" })).toBeTruthy();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * MAX_POLL_ATTEMPTS + 100);
    });

    expect(screen.getByText(GITHUB_POLL_TIMEOUT_MESSAGE)).toBeTruthy();
    const connect = screen.getByRole("button", { name: "连接 GitHub" }) as HTMLButtonElement;
    expect(connect.disabled).toBe(false);
    expect(screen.queryByRole("button", { name: "取消等待" })).toBeNull();
  });

  it("点击取消等待：展示取消文案、停止轮询并结束 busy", async () => {
    render(<GitHubConnectorCard />);
    await flush();

    await startConnecting();
    fireEvent.click(screen.getByRole("button", { name: "取消等待" }));
    await flush();

    expect(screen.getByText(GITHUB_POLL_CANCELLED_MESSAGE)).toBeTruthy();
    const connect = screen.getByRole("button", { name: "连接 GitHub" }) as HTMLButtonElement;
    expect(connect.disabled).toBe(false);
    expect(screen.queryByRole("button", { name: "取消等待" })).toBeNull();

    // 取消后不应再继续轮询。
    mocks.githubStatus.mockClear();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 3);
    });
    expect(mocks.githubStatus).not.toHaveBeenCalled();
    expect(screen.queryByText(GITHUB_POLL_TIMEOUT_MESSAGE)).toBeNull();
  });

  it("轮询到已连接即停止，不出现超时文案", async () => {
    mocks.githubStatus.mockResolvedValueOnce(status());
    mocks.githubStatus.mockResolvedValue(connectedStatus());

    render(<GitHubConnectorCard />);
    await flush();
    await startConnecting();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS + 50);
    });
    expect(screen.getByText("@qiuli55")).toBeTruthy();

    const callsAfterConnected = mocks.githubStatus.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * MAX_POLL_ATTEMPTS);
    });
    expect(mocks.githubStatus.mock.calls.length).toBe(callsAfterConnected);
    expect(screen.queryByText(GITHUB_POLL_TIMEOUT_MESSAGE)).toBeNull();
  });
});
