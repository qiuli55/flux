import { strict as assert } from "node:assert";
import { EventEmitter } from "node:events";
import { test } from "node:test";

import {
  attachBrowserNavigationGuard,
  BROWSER_HOME,
  emptyBrowserState,
  resolveBrowserUrl,
  resolveHttpUrl,
  viewBounds,
} from "../dist/browser.js";

const BLOCKED = ["http://127.0.0.1:5180"];

function makeWebContents() {
  return new EventEmitter();
}

function emitNavigation(wc, event, url, extra = {}) {
  const details = { url, isMainFrame: true, preventDefault: () => { details.prevented = true; }, ...extra };
  if (event === "will-frame-navigate") wc.emit(event, details);
  else wc.emit(event, details, url, false, true, 0, 0);
  return details;
}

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

test("navigation guard blocks both will-navigate and will-redirect to blocked origins", () => {
  for (const eventName of ["will-navigate", "will-redirect", "will-frame-navigate"]) {
    const wc = makeWebContents();
    const messages = [];
    attachBrowserNavigationGuard(wc, () => BLOCKED, { onBlocked: (message) => messages.push(message) });

    const details = emitNavigation(wc, eventName, "http://127.0.0.1:5180/api/v1/health");

    assert.equal(details.prevented, true, `${eventName} must be cancelled`);
    assert.equal(messages.length, 1, `${eventName} must report one failure`);
    assert.match(messages[0], /Agent 浏览器/);
    assert.match(messages[0], /工作台或后端自身/);
    assert.match(messages[0], /导航已取消/);
  }
});

test("navigation guard covers redirects, not just will-navigate", () => {
  const wc = makeWebContents();
  const messages = [];
  attachBrowserNavigationGuard(wc, () => BLOCKED, { onBlocked: (message) => messages.push(message) });

  // 只有 will-redirect：30x 跳转同样必须被取消，不能只靠 will-navigate。
  const redirect = emitNavigation(wc, "will-redirect", "http://127.0.0.1:5180/solo");
  assert.equal(redirect.prevented, true);
  assert.equal(messages.length, 1);
});

test("navigation guard allows ordinary http/https navigations and redirects", () => {
  for (const eventName of ["will-navigate", "will-redirect", "will-frame-navigate"]) {
    const wc = makeWebContents();
    let blocked = 0;
    attachBrowserNavigationGuard(wc, () => BLOCKED, { onBlocked: () => { blocked += 1; } });

    assert.equal(emitNavigation(wc, eventName, "https://example.com/a").prevented, undefined);
    assert.equal(emitNavigation(wc, eventName, "http://localhost:5173/preview").prevented, undefined);
    assert.equal(blocked, 0);
  }
});

test("navigation guard treats localhost and 127.0.0.1 on the same port as blocked", () => {
  const wc = makeWebContents();
  const messages = [];
  attachBrowserNavigationGuard(wc, () => BLOCKED, { onBlocked: (message) => messages.push(message) });

  const alias = emitNavigation(wc, "will-redirect", "http://localhost:5180/api/v1/health");
  assert.equal(alias.prevented, true);
  assert.equal(messages.length, 1);
  assert.match(messages[0], /工作台或后端自身/);
});

test("navigation guard rejects dangerous schemes on navigation", () => {
  for (const eventName of ["will-navigate", "will-redirect"]) {
    const wc = makeWebContents();
    const messages = [];
    attachBrowserNavigationGuard(wc, () => BLOCKED, { onBlocked: (message) => messages.push(message) });

    const details = emitNavigation(wc, eventName, "file:///etc/passwd");
    assert.equal(details.prevented, true);
    assert.match(messages[0], /只允许打开 http \/ https 地址/);
    assert.match(messages[0], /导航已取消/);
  }
});

test("user browser guard uses the built-in browser wording", () => {
  const wc = makeWebContents();
  const messages = [];
  attachBrowserNavigationGuard(wc, () => BLOCKED, {
    label: "user",
    onBlocked: (message) => messages.push(message),
  });

  const details = emitNavigation(wc, "will-redirect", "http://127.0.0.1:5180/solo");
  assert.equal(details.prevented, true);
  assert.match(messages[0], /不能在内置浏览器里打开 Flux 工作台或后端自身/);
});

test("will-frame-navigate only guards the main frame so subframe about:blank is not blocked", () => {
  const wc = makeWebContents();
  let blocked = 0;
  attachBrowserNavigationGuard(wc, () => BLOCKED, { onBlocked: () => { blocked += 1; } });

  const subframe = emitNavigation(wc, "will-frame-navigate", "about:blank", { isMainFrame: false });
  assert.equal(subframe.prevented, undefined);
  assert.equal(blocked, 0);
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
