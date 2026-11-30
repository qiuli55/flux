import { strict as assert } from "node:assert";
import { once } from "node:events";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { BackendHost } from "../dist/backend.js";
import { dataDirectory, loadPreferences, savePreferences } from "../dist/config.js";
import { unusedPort } from "../dist/server.js";

const fixture = fileURLToPath(new URL("./fixtures/backend.mjs", import.meta.url));

test("configuration validates persisted port/bounds and tolerates corrupt files", async (t) => {
  const directory = await mkdtemp(join(tmpdir(), "flux-config-"));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const file = join(directory, "prefs.json");
  assert.deepEqual(await loadPreferences(file), {});
  await savePreferences(file, { port: 42123, workspaceRoot: directory, bounds: { width: 1400, height: 900 } });
  assert.equal((await loadPreferences(file)).port, 42123);
  assert.equal((await loadPreferences(file)).workspaceRoot, directory);
  await writeFile(file, JSON.stringify({ port: -1, bounds: { width: 2, height: 3 } }));
  assert.deepEqual(await loadPreferences(file), { bounds: { width: 960, height: 640, maximized: false } });
  await writeFile(file, "broken");
  assert.deepEqual(await loadPreferences(file), {});
  assert.equal(dataDirectory({ FLUX_DATA_DIR: directory }), directory);
});

async function host(mode = "ready") {
  const port = await unusedPort();
  return new BackendHost({ command: process.execPath, args: [fixture, String(port), mode], cwd: process.cwd(), env: process.env, origin: `http://127.0.0.1:${port}`, dataDir: "test-data", timeoutMs: 5000 });
}

test("owned backend becomes healthy, stops, and can restart on the same port", async (t) => {
  const backend = await host();
  t.after(() => backend.stop());
  const phases = [];
  backend.on("state", (state) => phases.push(state.phase));
  await backend.start();
  assert.equal(backend.snapshot().phase, "ready");
  await backend.stop();
  assert.equal(backend.snapshot().phase, "stopped");
  await backend.start();
  assert.equal(backend.snapshot().phase, "ready");
  assert.deepEqual(phases.slice(0, 3), ["starting", "ready", "stopped"]);
});

test("crash is reported with real stderr and never marked ready", async (t) => {
  const backend = await host("crash");
  t.after(() => backend.stop());
  await assert.rejects(backend.start(), /已退出/);
  assert.equal(backend.snapshot().phase, "failed");
  assert.match(backend.snapshot().logs.join("\n"), /fixture failed to migrate/);
});

test("spawn failure is a recoverable failed state", async (t) => {
  const backend = new BackendHost({ command: join(process.cwd(), "missing-python"), args: [], cwd: process.cwd(), env: process.env, origin: "http://127.0.0.1:1", dataDir: "test-data", timeoutMs: 1000 });
  t.after(() => backend.stop());
  await assert.rejects(backend.start(), /无法启动/);
  assert.equal(backend.snapshot().phase, "failed");
});

test("unexpected exit after readiness emits failed state", async (t) => {
  const backend = await host("late-crash");
  t.after(() => backend.stop());
  await backend.start();
  assert.equal(backend.snapshot().phase, "ready");
  const [state] = await once(backend, "state");
  assert.equal(state.phase, "failed");
  assert.match(state.message, /9/);
});
