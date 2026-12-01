import { strict as assert } from "node:assert";
import { access, mkdir, mkdtemp } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { _electron, chromium } from "playwright-core";
import electronPath from "electron";
import { captureDesktop } from "./capture.mjs";

const appDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const artifacts = join(appDir, "artifacts/chrome");
await mkdir(artifacts, { recursive: true });
const dataDir = await mkdtemp(join(artifacts, "data-"));
const app = await _electron.launch({ executablePath: electronPath, args: [appDir, "--disable-features=CalculateNativeWinOcclusion"], env: { ...process.env, FLUX_DATA_DIR: dataDir, FLUX_CLOUD_LOGIN_REQUIRED: "0", FLUX_LOG_LEVEL: "WARNING" }, timeout: 60000 });
const errors = [];
let browser;
try {
  const page = await app.firstWindow();
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (response) => { if (response.status() >= 400 && !response.url().includes("/api/")) errors.push(`${response.status()} ${response.url()}`); });
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false));
  await page.waitForURL(/\/solo$/, { timeout: 120000 });
  await page.locator("flux-window-bar").waitFor();
  await page.locator(".flx-app").waitFor();
  const origin = new URL(page.url()).origin;
  assert.equal(await page.getByRole("menubar", { name: "应用菜单" }).getByRole("menuitem").count(), 4);
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isMenuBarVisible()), false);
  const layout = await page.evaluate(() => ({
    top: document.querySelector(".flx-app").getBoundingClientRect().top,
    bottom: document.querySelector(".flx-app").getBoundingClientRect().bottom,
    height: innerHeight,
    drag: getComputedStyle(document.querySelector("flux-window-bar")).getPropertyValue("-webkit-app-region"),
    menuDrag: getComputedStyle(document.querySelector(".flux-chrome-menu")).getPropertyValue("-webkit-app-region"),
    logo: [...document.querySelectorAll('img[src$="flux-mark.svg"]')].every((image) => image.complete && image.naturalWidth > 0),
  }));
  assert.equal(layout.top, 40); assert.equal(layout.bottom, layout.height);
  assert.equal(layout.drag, "drag"); assert.equal(layout.menuDrag, "no-drag"); assert.equal(layout.logo, true);
  await page.goto(`${origin}/overview`);
  await page.locator(".fx-view-enter").waitFor();
  await page.waitForFunction(() => getComputedStyle(document.querySelector(".fx-view-enter")).opacity === "1");
  await captureDesktop(app, join(artifacts, "overview-light.png"));
  // A real native popup opens; close it from the host so this check is unattended.
  await page.evaluate(() => { document.querySelector('.flux-chrome-menu[data-menu="file"]').click(); });
  await app.evaluate(({ Menu, BrowserWindow }) => Menu.getApplicationMenu().getMenuItemById("file").submenu.closePopup(BrowserWindow.getAllWindows()[0]));
  await page.waitForFunction(() => document.querySelector('[data-menu="file"]').getAttribute("aria-expanded") === "false");
  await page.getByRole("button", { name: "切换深色主题", exact: true }).click();
  await page.waitForFunction(() => getComputedStyle(document.querySelector("flux-window-bar")).backgroundColor === "rgb(30, 29, 27)");
  await captureDesktop(app, join(artifacts, "overview-dark.png"));
  await page.getByRole("button", { name: "切换浅色主题", exact: true }).click();
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.setZoomFactor(1.25));
  await page.waitForFunction(() => Math.abs(document.querySelector(".flx-app").getBoundingClientRect().top * 1.25 - 40) < 2);
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.setZoomFactor(1));
  // Repeat native resize/restore/theme/zoom transitions; keep the original 125%
  // assertion above and use the same physical-height invariant on every pass.
  for (let pass = 0; pass < 3; pass++) {
    await page.getByRole("button", { name: "切换深色主题", exact: true }).click();
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.setZoomFactor(1.25));
    await page.waitForFunction(() => Math.abs(document.querySelector(".flx-app").getBoundingClientRect().top * 1.25 - 40) < 2);
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].maximize());
    await page.waitForFunction(() => Math.abs(document.querySelector(".flx-app").getBoundingClientRect().top * 1.25 - 40) < 2);
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].unmaximize());
    await page.getByRole("button", { name: "切换浅色主题", exact: true }).click();
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.setZoomFactor(1));
    await page.waitForFunction(() => Math.abs(document.querySelector(".flx-app").getBoundingClientRect().top - 40) < 2);
  }
  // Global native accelerator must still work while its separate menu row is hidden.
  await app.evaluate(({ dialog, BrowserWindow }) => {
    dialog.fluxOpenCount = 0; dialog.fluxKeys = [];
    dialog.showOpenDialog = async () => { dialog.fluxOpenCount++; return { canceled: true, filePaths: [] }; };
    const win = BrowserWindow.getAllWindows()[0]; win.focus(); win.webContents.focus();
    win.webContents.on("before-input-event", (_event, input) => dialog.fluxKeys.push(input));
  });
  await app.evaluate(({ BrowserWindow }) => {
    const contents = BrowserWindow.getAllWindows()[0].webContents;
    contents.sendInputEvent({ type: "keyDown", keyCode: "O", modifiers: ["control"] });
    contents.sendInputEvent({ type: "keyUp", keyCode: "O", modifiers: ["control"] });
  });
  await page.waitForTimeout(100);
  assert.equal(await app.evaluate(({ dialog }) => dialog.fluxOpenCount), 1, JSON.stringify(await app.evaluate(({ dialog, BrowserWindow }) => ({ keys: dialog.fluxKeys, focused: BrowserWindow.getAllWindows()[0].isFocused() }))));
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].maximize());
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isMaximized()), true);
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].unmaximize());
  await page.goto(`${origin}/_desktop/start`);
  await page.locator("flux-window-bar").waitFor();
  await captureDesktop(app, join(artifacts, "startup.png"));
  await page.goto(`${origin}/solo`);
  const popupPromise = app.waitForEvent("window");
  await page.evaluate(() => window.open(`${location.origin}/solo?fluxWindow=terminal`, "flux-chrome-terminal"));
  const popup = await popupPromise;
  await popup.locator("flux-window-bar").waitFor();
  await popup.locator(".tw.is-standalone").waitFor();
  const terminalLayout = await popup.locator(".tw.is-standalone").evaluate((node) => ({ top: node.getBoundingClientRect().top, bottom: node.getBoundingClientRect().bottom, height: innerHeight }));
  assert.equal(terminalLayout.top, 40); assert.equal(terminalLayout.bottom, terminalLayout.height);
  assert.equal(await popup.getByRole("menubar").getByRole("menuitem").count(), 4);
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().every((win) => !win.isMenuBarVisible())), true);
  await popup.close();
  // The same HTML in a browser must have no fake native chrome or desktop resources.
  let executablePath;
  for (const candidate of [process.env.FLUX_SMOKE_BROWSER, "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"].filter(Boolean)) {
    try { await access(candidate); executablePath = candidate; break; } catch {}
  }
  if (!executablePath) throw new Error("Set FLUX_SMOKE_BROWSER to an installed browser executable.");
  browser = await chromium.launch({ executablePath, headless: true });
  const context = await browser.newContext();
  const cookies = await app.evaluate(async ({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.session.cookies.get({}));
  await context.addCookies(cookies.map(({ name, value }) => ({ name, value, url: origin })));
  const web = await context.newPage();
  await web.goto(`${origin}/overview`); await web.locator(".flx-app").waitFor();
  assert.equal(await web.locator("flux-window-bar").count(), 0);
  assert.equal(await web.locator("#flux-chrome-script").count(), 0);
  assert.equal(await web.locator(".flx-app").evaluate((node) => node.getBoundingClientRect().top), 0);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify({ result: "passed", checks: ["40px shared chrome", "all native menus", "native menu popup", "Ctrl+O accelerator", "theme switching", "125% zoom", "maximize/restore", "boot chrome", "terminal popup chrome and bounds", "browser without desktop chrome"], artifacts, dataDir }, null, 2));
} catch (error) {
  const failedPage = app.windows()[0];
  console.error("CHROME_GEOMETRY", JSON.stringify({
    renderer: await failedPage?.evaluate(() => ({
      top: document.querySelector(".flx-app")?.getBoundingClientRect().top,
      bar: document.querySelector("flux-window-bar")?.getBoundingClientRect().height,
      ratio: devicePixelRatio, visibility: document.visibilityState,
      overlay: navigator.windowControlsOverlay?.getTitlebarAreaRect().toJSON(),
      padding: getComputedStyle(document.body).paddingTop,
    })).catch(() => undefined),
    host: await app.evaluate(({ BrowserWindow }) => {
      const win = BrowserWindow.getAllWindows()[0];
      return { zoom: win.webContents.getZoomFactor(), visible: win.isVisible(), minimized: win.isMinimized() };
    }).catch(() => undefined),
  }));
  await captureDesktop(app, join(artifacts, "failure.png")).catch(() => undefined);
  console.error(errors); throw error;
} finally { await browser?.close(); await app.close(); }
