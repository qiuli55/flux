import { strict as assert } from "node:assert";
import { access, mkdir, mkdtemp } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { _electron, chromium } from "playwright-core";
import electronPath from "electron";
import { captureDesktop } from "./capture.mjs";

// No production account requests: native login/exchange responses are mocked.
const appDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const artifacts = join(appDir, "artifacts/login");
await mkdir(artifacts, { recursive: true });
const dataDir = await mkdtemp(join(artifacts, "data-"));
const python = process.env.FLUX_PYTHON_PATH;
assert.ok(python, "Set FLUX_PYTHON_PATH to a backend-ready Python");
const app = await _electron.launch({
  executablePath: electronPath, args: [appDir, "--disable-features=CalculateNativeWinOcclusion"],
  env: { ...process.env, FLUX_DATA_DIR: dataDir, FLUX_CLOUD_LOGIN_REQUIRED: "1", FLUX_PYTHON_PATH: join(dataDir, "missing-python"), FLUX_LOG_LEVEL: "WARNING" }, timeout: 60_000,
});
const errors = [];
let browser;
try {
  const page = await app.firstWindow();
  page.on("pageerror", (error) => errors.push(error.message));
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false));
  await page.getByRole("button", { name: "再试一次" }).waitFor();
  await page.locator("flux-window-bar").waitFor();
  assert.equal(await page.locator(".flux-launch-failure details").getAttribute("open"), null);
  const paint = () => page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await paint();
  await captureDesktop(app, join(artifacts, "failure.png"));
  await app.evaluate((_electron, executable) => { process.env.FLUX_PYTHON_PATH = executable; }, python);
  await page.getByRole("button", { name: "再试一次" }).click();
  await page.locator(".flux-launch-screen:not(.is-failed)").waitFor();
  assert.doesNotMatch(await page.locator("main").innerText(), /正在|迁移|连接|准备/);
  await page.emulateMedia({ reducedMotion: "reduce" });
  assert.equal(await page.locator(".flux-launch-emblem img").evaluate((node) => getComputedStyle(node).animationName), "none");
  await paint();
  await captureDesktop(app, join(artifacts, "animation.png"));
  await page.getByRole("heading", { name: "欢迎回来" }).waitFor({ timeout: 120_000 });
  await paint();
  await captureDesktop(app, join(artifacts, "desktop-login.png"));
  const origin = new URL(page.url()).origin;
  assert.equal(await page.locator("#flux-identifier").evaluate((node) => document.activeElement === node), true);
  await app.evaluate(({ BrowserWindow }) => { const win = BrowserWindow.getAllWindows()[0]; win.setSize(960, 640); win.webContents.setZoomFactor(1.25); });
  assert.ok(await page.locator(".flux-login-submit").evaluate((node) => node.getBoundingClientRect().width > 180));
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await app.evaluate(({ BrowserWindow }) => { const win = BrowserWindow.getAllWindows()[0]; win.webContents.setZoomFactor(1); win.setSize(1440, 940); });
  await app.evaluate(({ shell }) => { shell.fluxOpened = []; shell.openExternal = async (url) => { shell.fluxOpened.push(url); }; });
  await page.getByRole("button", { name: "使用 GitHub 登录" }).click();
  await page.getByRole("button", { name: "我已完成登录" }).waitFor();
  const opened = await app.evaluate(({ shell }) => shell.fluxOpened);
  assert.equal(opened.length, 1);
  assert.equal(new URL(opened[0]).protocol, "https:");
  assert.equal(new URL(opened[0]).pathname, "/api/auth/oauth/github/start");
  assert.equal(new URL(new URL(opened[0]).searchParams.get("next")).origin, origin);

  // Plain Web uses the same form, with browser authorization links and no chrome.
  let executablePath;
  for (const candidate of [process.env.FLUX_SMOKE_BROWSER, "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/chromium", "/usr/bin/google-chrome"].filter(Boolean)) {
    try { await access(candidate); executablePath = candidate; break; } catch {}
  }
  assert.ok(executablePath, "Set FLUX_SMOKE_BROWSER");
  browser = await chromium.launch({ executablePath, headless: true });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  const cookies = await app.evaluate(async ({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.session.cookies.get({}));
  await context.addCookies(cookies.map(({ name, value }) => ({ name, value, url: origin })));
  const web = await context.newPage();
  await web.goto(`${origin}/ide?section=changes`);
  await web.getByLabel("邮箱或用户名").waitFor();
  assert.equal(await web.locator("flux-window-bar").count(), 0);
  assert.match(await web.getByRole("link", { name: "注册或找回密码" }).getAttribute("href"), /^https:/);
  await web.screenshot({ path: join(artifacts, "web-login.png") });
  await web.setViewportSize({ width: 390, height: 844 });
  assert.equal(await web.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  await web.screenshot({ path: join(artifacts, "web-login-narrow.png") });

  await page.route("**/api/v1/cloud/exchange", (route) => route.fulfill({ status: 401, json: { success: false, message: "登录码无效或已过期，请重新授权" } }));
  await page.goto(`${origin}/ide?code=expired-code&section=changes`);
  await page.getByRole("alert").filter({ hasText: "登录码无效或已过期" }).waitFor();
  assert.equal(new URL(page.url()).search, "?section=changes");
  await page.getByRole("button", { name: "重新连接" }).click();
  await page.getByLabel("邮箱或用户名").waitFor();
  let attempts = 0;
  await page.route("**/api/v1/cloud/login", async (route) => {
    const body = route.request().postDataJSON();
    assert.deepEqual(body, { identifier: "demo-member", password: "test-only-password" });
    attempts++;
    await route.fulfill(attempts === 1 ? { status: 401, json: { success: false, message: "账号或密码不正确" } } : { status: 200, json: { success: true, data: { access_token: "test-only-access", refresh_token: "test-only-refresh", expires_in: 1800, user: { id: 7, username: "demo-member" } } } });
  });
  await page.getByLabel("邮箱或用户名").fill("demo-member");
  await page.getByLabel("密码", { exact: true }).fill("test-only-password");
  await page.getByRole("button", { name: "显示密码" }).click();
  assert.equal(await page.getByLabel("密码", { exact: true }).getAttribute("type"), "text");
  await page.getByLabel("密码", { exact: true }).press("Enter");
  await page.getByRole("alert").filter({ hasText: "账号或密码不正确" }).waitFor();
  assert.equal(await page.getByLabel("邮箱或用户名").inputValue(), "demo-member");
  await captureDesktop(app, join(artifacts, "login-error.png"));
  await page.getByLabel("密码", { exact: true }).press("Enter");
  await page.locator(".flx-app").waitFor();
  assert.equal(new URL(page.url()).pathname + new URL(page.url()).search, "/ide?section=changes");
  const stored = await page.evaluate(() => localStorage.getItem("flux.cloud.session"));
  assert.equal(JSON.parse(stored).user.id, "7");
  assert.ok(!stored.includes("test-only-password"));
  await page.reload();
  await page.locator(".flx-app").waitFor();
  assert.equal(await page.getByRole("form", { name: "登录 Flux" }).count(), 0);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ result: "passed", checks: ["startup failure/retry", "quiet animation", "reduced motion", "desktop and Web forms", "narrow layout", "125% login zoom", "browser authorization", "expired callback", "password rejection/retry", "Enter and reveal", "preserved route", "saved-session restart"], artifacts, dataDir }, null, 2));
} catch (error) {
  await captureDesktop(app, join(artifacts, "unexpected-failure.png")).catch(() => undefined);
  throw error;
} finally { await browser?.close(); await app.close(); }
