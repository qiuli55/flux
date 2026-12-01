import { describe, expect, it } from "vitest";

import { BROWSER_HOME, resolveBrowserAddress } from "./browserAddress";

describe("内置浏览器地址解析", () => {
  it("接受 http / https 网址", () => {
    expect(resolveBrowserAddress("https://example.com/a?b=1")).toEqual({
      kind: "url",
      url: "https://example.com/a?b=1",
    });
    expect(resolveBrowserAddress("http://localhost:5173")).toEqual({
      kind: "url",
      url: "http://localhost:5173/",
    });
  });

  it("拒绝 file / javascript / data 等危险协议", () => {
    for (const input of [
      "file:///etc/passwd",
      "javascript:alert(1)",
      "data:text/html,<b>x</b>",
      "about:blank",
    ]) {
      const result = resolveBrowserAddress(input);
      expect(result.kind).toBe("error");
      expect(result.message).toContain("http / https");
    }
  });

  it("不能让内置浏览器打开工作台或后端自身", () => {
    const result = resolveBrowserAddress("https://flux.example.com/app", [
      "https://flux.example.com",
    ]);
    expect(result.kind).toBe("error");
    expect(result.message).toContain("Flux 工作台或后端自身");

    const alias = resolveBrowserAddress("http://localhost:5180/api", [
      "http://127.0.0.1:5180",
    ]);
    expect(alias.kind).toBe("error");
    // 其它本地端口仍允许预览。
    expect(
      resolveBrowserAddress("http://localhost:5173", ["http://127.0.0.1:5180"]).kind,
    ).toBe("url");
  });

  it("无协议的域名补 https，localhost 补 http", () => {
    expect(resolveBrowserAddress("example.com")).toEqual({
      kind: "url",
      url: "https://example.com/",
    });
    expect(resolveBrowserAddress("localhost:8000/x")).toEqual({
      kind: "url",
      url: "http://localhost:8000/x",
    });
  });

  it("非 URL 文本按搜索处理，空地址回主页", () => {
    const searched = resolveBrowserAddress("Flux 是什么");
    expect(searched.kind).toBe("search");
    expect(searched.url).toContain("bing.com/search");
    expect(resolveBrowserAddress("").url).toBe(BROWSER_HOME);
  });
});
