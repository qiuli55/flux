import { strict as assert } from "node:assert";
import { test } from "node:test";

import {
  BROWSER_HOME,
  emptyBrowserState,
  resolveBrowserUrl,
  resolveHttpUrl,
  viewBounds,
} from "../dist/browser.js";

test("user address bar accepts http/https, hostnames and search text", () => {
  assert.deepEqual(resolveBrowserUrl("https://example.com/a"), {
    ok: true,
    url: "https://example.com/a",
  });
  assert.equal(resolveBrowserUrl("example.com").url, "https://example.com/");
  assert.equal(resolveBrowserUrl("localhost:5173").url, "http://localhost:5173/");
  assert.equal(resolveBrowserUrl("").url, BROWSER_HOME);
  assert.match(resolveBrowserUrl("Flux 是什么").url, /bing\.com\/search/);
});

test("dangerous schemes and the workbench/backend origins are rejected", () => {
  for (const input of ["file:///etc/passwd", "javascript:alert(1)", "data:text/html,x"]) {
    const result = resolveBrowserUrl(input, ["http://127.0.0.1:5180"]);
    assert.equal(result.ok, false);
    assert.match(result.message, /http \/ https/);
  }
  const blocked = resolveBrowserUrl("http://127.0.0.1:5180/api/v1/health", [
    "http://127.0.0.1:5180",
  ]);
  assert.equal(blocked.ok, false);
  assert.match(blocked.message, /工作台或后端自身/);
  // localhost 与 127.0.0.1 指向同一服务，按端口一并拦截。
  const alias = resolveBrowserUrl("http://localhost:5180/api/v1/health", [
    "http://127.0.0.1:5180",
  ]);
  assert.equal(alias.ok, false);
  // 其它本地端口仍然可以预览。
  assert.equal(resolveBrowserUrl("http://localhost:5173", ["http://127.0.0.1:5180"]).ok, true);
});

test("agent navigation only allows complete http/https URLs", () => {
  assert.equal(resolveHttpUrl("https://example.com").ok, true);
  for (const input of ["example.com", "file:///etc/passwd", "javascript:1", ""]) {
    assert.equal(resolveHttpUrl(input).ok, false);
  }
});

test("renderer bounds are converted to DIP and clamped inside the window", () => {
  assert.deepEqual(viewBounds({ x: 10, y: 20, width: 300, height: 400 }, 1, 1440, 900), {
    x: 10,
    y: 20,
    width: 300,
    height: 400,
  });
  // 125% 缩放：CSS px × zoom，并夹到窗口内。
  assert.deepEqual(viewBounds({ x: 1100, y: 800, width: 400, height: 300 }, 1.25, 1440, 900), {
    x: 1375,
    y: 899,
    width: 65,
    height: 1,
  });
  assert.equal(viewBounds(null, 1, 1440, 900), null);
  assert.equal(viewBounds({ x: 0, y: 0, width: 0, height: 10 }, 1, 1440, 900), null);
  assert.equal(viewBounds({ x: NaN, y: 0, width: 1, height: 1 }, 1, 1440, 900), null);
});

test("browser state starts empty", () => {
  assert.deepEqual(emptyBrowserState(), {
    url: "",
    title: "",
    can_go_back: false,
    can_go_forward: false,
    loading: false,
  });
});
