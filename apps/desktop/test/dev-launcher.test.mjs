import { strict as assert } from "node:assert";
import { execFileSync } from "node:child_process";
import { mkdtemp, mkdir, utimes, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

test("Windows shortcut rebuilds missing/stale assets but reuses an unchanged build", { skip: process.platform !== "win32" }, async () => {
  const directory = await mkdtemp(join(tmpdir(), "flux-launcher-test-"));
  const sources = join(directory, "src"); await mkdir(sources);
  const source = join(sources, "app.ts"); await writeFile(source, "export {};");
  const output = join(directory, "main.js"); await writeFile(output, "// built");
  const before = new Date(Date.now() - 10_000), built = new Date(Date.now() - 5_000);
  await utimes(source, before, before); await utimes(sources, before, before);
  await utimes(output, built, built);
  const quote = (value) => `'${value.replaceAll("'", "''")}'`;
  const helper = fileURLToPath(new URL("../../../scripts/desktop-build-state.ps1", import.meta.url));
  const required = (file = output, input = sources) => execFileSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command",
    `. ${quote(helper)}; Test-FluxBuildRequired -Outputs @(${quote(file)}) -Inputs @(${quote(input)})`], { encoding: "utf8", windowsHide: true }).trim();
  assert.equal(required(), "False");
  assert.equal(required(join(directory, "missing.js")), "True");
  assert.equal(required(output, join(directory, "missing-src")), "True");
  const changed = new Date(); await utimes(source, changed, changed);
  assert.equal(required(), "True");
  await utimes(source, before, before); await utimes(sources, changed, changed);
  assert.equal(required(), "True", "directory change detects deleted or renamed sources");
});
