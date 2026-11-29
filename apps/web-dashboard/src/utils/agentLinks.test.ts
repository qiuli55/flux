/**
 * 授权 URL 白名单纯函数：与后端 `parse_login_url` 同一套规则。
 */
import { describe, expect, it } from "vitest";

import { isOfficialAgentLoginUrl } from "./agentLinks";

describe("isOfficialAgentLoginUrl", () => {
  it.each([
    "https://cursor.com/login?x=1",
    "https://www.cursor.com/login?x=1",
    "https://cursor.sh/login?x=1",
  ])("接受 Cursor 官方链接 %s", (url) => {
    expect(isOfficialAgentLoginUrl("cursor", url)).toBe(true);
  });

  it.each([
    "https://accounts.google.com/o/oauth2/v2/auth?x=1",
    "https://antigravity.google/oauth?x=1",
  ])("接受 Antigravity 官方链接 %s", (url) => {
    expect(isOfficialAgentLoginUrl("antigravity", url)).toBe(true);
  });

  it.each([
    // userinfo 绕过
    "https://cursor.com:443@example.invalid/login",
    "https://cursor.com@example.invalid/login",
    // 明文 / 相似域名 / 独立域名
    "http://cursor.com/login",
    "https://cursor.com.example.invalid/login",
    "https://evil.example/login",
  ])("拒绝 Cursor 非法链接 %s", (url) => {
    expect(isOfficialAgentLoginUrl("cursor", url)).toBe(false);
  });

  it.each([
    "https://accounts.google.com:443@example.invalid/x",
    "https://accounts.google.com@example.invalid/x",
    "https://sites.google.com/evil-page",
    "https://mail.google.com/mail/u/0",
    "https://google.com/o/oauth2",
    "http://accounts.google.com/o/oauth2",
    "https://accounts.google.com.example.invalid/x",
  ])("拒绝 Antigravity 非法链接 %s", (url) => {
    expect(isOfficialAgentLoginUrl("antigravity", url)).toBe(false);
  });

  it("空串与不可解析的值一律拒绝", () => {
    expect(isOfficialAgentLoginUrl("cursor", "")).toBe(false);
    expect(isOfficialAgentLoginUrl("cursor", "not a url")).toBe(false);
  });
});
