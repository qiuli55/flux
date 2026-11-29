/**
 * 订阅 API 最小单测：只验证端点/信封/错误透传，不访问真实后端或 Google。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "./client";
import { subscriptionsApi } from "./subscriptions";

const fetchMock = vi.fn();

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("subscriptionsApi", () => {
  it("读取 Gemini 状态并从信封里取 data", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        success: true,
        code: "ok",
        message: "",
        data: {
          logged_in: false,
          authorized: false,
          auth_mode: "none",
          status: "disconnected",
          personal_path: { mode: "api_key", key_provider: "gemini" },
          quota: { official_quota_wired: false, message: "尚未接入" },
        },
      }),
    );

    const status = await subscriptionsApi.geminiStatus();
    expect(status.logged_in).toBe(false);
    expect(status.personal_path?.key_provider).toBe("gemini");
    expect(fetchMock.mock.calls[0]?.[0]).toContain("/gemini");
  });

  it("启动企业登录时 POST 到 /gemini/login", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse({
        success: true,
        code: "ok",
        message: "",
        data: { login_id: "l1", status: "pending", authorize_url: "https://accounts.google.com/x" },
      }),
    );

    const session = await subscriptionsApi.startGeminiLogin();
    expect(session.login_id).toBe("l1");
    expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ method: "POST" });
  });

  it("后端拒绝时抛出带中文 message 的 ApiError，不假装成功", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        { success: false, code: "configuration_error", message: "未配置企业 Google Cloud OAuth 客户端" },
        503,
      ),
    );

    await expect(subscriptionsApi.startGeminiLogin()).rejects.toMatchObject({
      name: "ApiError",
      message: "未配置企业 Google Cloud OAuth 客户端",
    } satisfies Partial<ApiError>);
  });
});
