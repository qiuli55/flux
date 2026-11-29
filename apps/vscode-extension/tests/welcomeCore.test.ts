/**
 * `welcomeCore` 的纯单测：CSP / nonce / 动作白名单 / HTML 转义。
 * 不 import `vscode`，可直接用 `node --test` 运行。
 */

import test from "node:test";
import assert from "node:assert/strict";

import {
  WELCOME_ACTIONS,
  buildCsp,
  escapeHtml,
  makeNonce,
  parseWelcomeAction,
  renderActionButton,
} from "../src/welcomeCore";

test("CSP 默认全禁，script-src 使用 nonce，且不含 unsafe-eval", () => {
  const csp = buildCsp("vscode-webview://abc", "deadbeef");
  assert.match(csp, /default-src 'none'/);
  assert.match(csp, /script-src 'nonce-deadbeef'/);
  assert.doesNotMatch(csp, /unsafe-eval/);
  assert.match(csp, /style-src vscode-webview:\/\/abc 'unsafe-inline'/);
});

test("nonce 使用 crypto.randomBytes，长度固定且不重复", () => {
  const first = makeNonce();
  const second = makeNonce();
  assert.equal(first.length, 32);
  assert.match(first, /^[0-9a-f]{32}$/);
  assert.notEqual(first, second);
  assert.equal(makeNonce(8).length, 16);
});

test("动作白名单只接受四个动作", () => {
  for (const action of WELCOME_ACTIONS) {
    assert.equal(parseWelcomeAction({ type: "action", action }), action);
  }
  assert.equal(parseWelcomeAction({ type: "action", action: "openTerminal" }), null);
  assert.equal(parseWelcomeAction({ type: "action", action: "constructor" }), null);
  assert.equal(parseWelcomeAction({ type: "action", action: 42 }), null);
  assert.equal(parseWelcomeAction({ type: "status", action: "openFolder" }), null);
  assert.equal(parseWelcomeAction(null), null);
  assert.equal(parseWelcomeAction("action"), null);
});

test("HTML 转义覆盖 <script>、&、引号等危险字符", () => {
  const escaped = escapeHtml(`<script>alert("x&y")</script>`);
  assert.equal(
    escaped,
    "&lt;script&gt;alert(&quot;x&amp;y&quot;)&lt;/script&gt;"
  );
  assert.ok(!escaped.includes("<script>"));
  assert.equal(escapeHtml("plain"), "plain");
});

test("动作按钮的所有动态文案都经过转义", () => {
  const html = renderActionButton({
    action: "openFolder",
    mark: "<",
    label: "<script>alert(1)</script>",
    detail: "a & b",
  });
  assert.ok(!html.includes("<script>"));
  assert.match(html, /&lt;script&gt;/);
  assert.match(html, /a &amp; b/);
  assert.match(html, /data-action="openFolder"/);
  assert.match(html, /class="action"/);
});
