import { strict as assert } from "node:assert";
import { mkdir, mkdtemp, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { performance } from "node:perf_hooks";
import { _electron } from "playwright-core";
import electronPath from "electron";
import { captureDesktop } from "./capture.mjs";

const appDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const artifacts = join(appDir, "artifacts/startup");
const label = process.argv.find((arg) => arg.startsWith("--label="))?.slice(8) || "current";
const runs = Number(process.argv.find((arg) => arg.startsWith("--runs="))?.slice(7) || 3);
assert.match(label, /^[a-z0-9-]+$/i);
assert.ok(Number.isInteger(runs) && runs >= 1 && runs <= 5);
await mkdir(artifacts, { recursive: true });
const dataDir = await mkdtemp(join(artifacts, `${label}-data-`));
const samples = [];
for (let run = 0; run < runs; run++) {
  const started = performance.now();
  const app = await _electron.launch({
    executablePath: electronPath,
    args: [appDir, "--disable-features=CalculateNativeWinOcclusion"],
    env: { ...process.env, FLUX_DATA_DIR: dataDir, FLUX_CLOUD_LOGIN_REQUIRED: "0", FLUX_LOG_LEVEL: "WARNING" },
    timeout: 60_000,
  });
  try {
    const page = await app.firstWindow();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.setBackgroundThrottling(false));
    await page.locator("main, .flux-launch-screen, .flx-app").first().waitFor({ timeout: 120_000 });
    const firstContentMs = Math.round(performance.now() - started);
    if (run === 0) await captureDesktop(app, join(artifacts, `${label}-first-frame.png`));
    await page.waitForURL(/\/solo$/, { timeout: 120_000 });
    await page.locator(".fx-root").waitFor({ timeout: 120_000 });
    const interactiveMs = Math.round(performance.now() - started);
    const state = await page.evaluate(() => window.fluxDesktop.getState());
    assert.equal(state.phase, "ready");
    assert.deepEqual(errors, []);
    const sample = { run: run + 1, mode: run === 0 ? "fresh-data" : "repeat", firstContentMs, interactiveMs };
    samples.push(sample);
    console.log(JSON.stringify(sample));
  } finally { await app.close(); }
}
const report = { label, platform: process.platform, recordedAt: new Date().toISOString(), dataDir, samples };
await writeFile(join(artifacts, `${label}.json`), JSON.stringify(report, null, 2));
console.log(JSON.stringify({ result: "passed", ...report }, null, 2));
