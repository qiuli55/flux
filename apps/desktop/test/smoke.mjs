import { strict as assert } from "node:assert";
import { execFileSync } from "node:child_process";
import { mkdir, mkdtemp } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { _electron } from "playwright-core";
import { captureDesktop } from "./capture.mjs";

const appDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
process.env.ELECTRON_CACHE ??= join(appDir, "../../.cache/electron");
const { default: electronPath } = await import("electron");
const artifacts = join(appDir, "artifacts");
await mkdir(artifacts, { recursive: true });
const dataDir = await mkdtemp(join(tmpdir(), "flux-desktop-smoke-"));
const initialWorkspace = join(dataDir, "workspace");
await mkdir(initialWorkspace);
execFileSync(process.env.FLUX_GIT_PATH || "git", [
  "init",
  "--quiet",
  initialWorkspace,
]);
const app = await _electron.launch({
  executablePath: process.env.FLUX_SMOKE_EXECUTABLE || electronPath,
  args: [
    ...(process.env.FLUX_SMOKE_EXECUTABLE ? [] : [appDir]),
    "--disable-features=CalculateNativeWinOcclusion",
  ],
  env: {
    ...process.env,
    FLUX_DATA_DIR: dataDir,
    FLUX_CLOUD_LOGIN_REQUIRED: "0",
    FLUX_LOG_LEVEL: "WARNING",
  },
  timeout: 60_000,
});
const consoleErrors = [];
const networkErrors = [];
let origin = "";
try {
  const page = await app.firstWindow();
  // Window occlusion must not suspend screenshot frames in unattended test runs.
  await app.evaluate(({ BrowserWindow }) => {
    BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false);
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  page.on("pageerror", (error) => consoleErrors.push(error.message));
  page.on("console", (message) => {
    if (
      message.type() === "error" &&
      !message.text().startsWith("Failed to load resource:")
    )
      consoleErrors.push(message.text());
  });
  page.on("response", (response) => {
    if (response.status() >= 400)
      void response
        .text()
        .then((body) =>
          networkErrors.push({
            url: response.url(),
            status: response.status(),
            body,
          }),
        )
        .catch(() => undefined);
  });
  await page.waitForURL(/\/solo$/, { timeout: 120_000 });
  await page.locator(".fx-root").waitFor({ timeout: 30_000 });
  origin = new URL(page.url()).origin;
  const status = await page.evaluate(() => window.fluxDesktop.getState());
  assert.equal(status.phase, "ready");
  const health = await page.evaluate(async () =>
    (await fetch("/api/v1/health")).json(),
  );
  assert.equal(health.success, true);
  assert.equal(health.data.status, "ok");
  const capabilities = await page.evaluate(() => ({
    bridge: window.fluxDesktop.isDesktop,
    node: typeof window.require,
    platform: window.fluxDesktop.platform,
  }));
  assert.equal(capabilities.bridge, true);
  assert.equal(capabilities.node, "undefined");
  const modes = page.getByRole("navigation", { name: "工作模式" });
  await modes.getByRole("button", { name: "IDE", exact: true }).click();
  await page.waitForURL(/\/ide$/);
  await page.locator(".flux-workspace-trigger").click();
  await page.getByRole("button", { name: /打开本地文件夹/ }).waitFor();
  await captureDesktop(app, join(artifacts, "desktop-ide.png"));
  await page.getByRole("button", { name: "关闭工作目录菜单" }).click();
  // Exercise the native bridge and the real PUT endpoint without a human file dialog.
  const workspace = join(dataDir, "selected-project");
  await mkdir(workspace);
  execFileSync(process.env.FLUX_GIT_PATH || "git", [
    "init",
    "--quiet",
    workspace,
  ]);
  await app.evaluate(({ dialog }, root) => {
    dialog.showOpenDialog = async () => ({
      canceled: false,
      filePaths: [root],
    });
  }, workspace);
  const selected = await page.evaluate(() =>
    window.fluxDesktop.chooseWorkspaceRoot(),
  );
  assert.equal(selected.replaceAll("\\", "/"), workspace.replaceAll("\\", "/"));
  const selectedRoot = await page.evaluate(
    async () =>
      (await (await fetch("/api/v1/workspace/root")).json()).data.root,
  );
  assert.equal(
    selectedRoot.replaceAll("\\", "/"),
    workspace.replaceAll("\\", "/"),
  );
  await page.reload();
  await page.locator(".fx-root").waitFor();
  await modes.getByRole("button", { name: "Solo", exact: true }).click();
  await page.getByRole("button", { name: "打开工作台导航", exact: true }).click();
  await page.getByRole("menuitem", { name: "系统诊断", exact: true }).click();
  await page.waitForURL(/\/diagnostics$/);
  await page.getByText("后端正常 · local", { exact: true }).waitFor();
  await page.locator(".fx-view-enter:visible").waitFor();
  await page.waitForFunction(() => {
    const content = [...document.querySelectorAll(".fx-view-enter")].find((item) => item.getClientRects().length > 0);
    return content && getComputedStyle(content).opacity === "1";
  });
  await captureDesktop(app, join(artifacts, "desktop-diagnostics.png"));
  assert.deepEqual(consoleErrors, []);
  assert.deepEqual(networkErrors, []);
  console.log(
    JSON.stringify(
      {
        result: "passed",
        mode: process.env.FLUX_SMOKE_EXECUTABLE ? "packaged" : "development",
        origin,
        dataDir,
        capabilities,
        health: health.data.status,
        workspace: selectedRoot,
        screenshots: artifacts,
      },
      null,
      2,
    ),
  );
} catch (error) {
  const page = app.windows()[0];
  if (page) {
    await captureDesktop(app, join(artifacts, "desktop-failure.png")).catch(
      () => undefined,
    );
    console.error("NETWORK_ERRORS", networkErrors);
    console.error(
      "DESKTOP_STATE",
      await page
        .evaluate(() => window.fluxDesktop?.getState())
        .catch(() => undefined),
    );
  }
  throw error;
} finally {
  await app.close();
}
if (origin) {
  await assert.rejects(
    fetch(`${origin}/api/v1/health`, { signal: AbortSignal.timeout(2000) }),
  );
  console.log("Desktop origin closed cleanly.");
}
