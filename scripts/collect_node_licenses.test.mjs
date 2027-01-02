import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("./collect_node_licenses.mjs", import.meta.url));

function fixture(t, name = "fixture", version = "1.0.0") {
  const cwd = mkdtempSync(join(tmpdir(), "flux-notices-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const dir = join(cwd, "node_modules", name);
  mkdirSync(dir, { recursive: true });
  mkdirSync(join(cwd, "dist"));
  const packages = {
    "": {},
    [`node_modules/${name}`]: { version },
    "node_modules/dev-only": { dev: true },
    "node_modules/not-installed": { optional: true },
  };
  writeFileSync(join(cwd, "package-lock.json"), JSON.stringify({ packages }));
  writeFileSync(join(dir, "package.json"), JSON.stringify({ name, version, license: "MIT" }));
  const collect = () => {
    execFileSync(process.execPath, [script], { cwd, stdio: "pipe" });
    return readFileSync(join(cwd, "dist", "THIRD_PARTY_NOTICES.txt"), "utf8");
  };
  return { dir, collect };
}

test("collects split licenses and notices without copying code or directories", t => {
  const { dir, collect } = fixture(t);
  mkdirSync(join(dir, "LICENSE"));
  writeFileSync(join(dir, "license.js"), "code");
  writeFileSync(join(dir, "THIRD-PARTY-NOTICES.md"), "notice");
  assert.throws(collect, /Missing license/);
  writeFileSync(join(dir, "LICENSE-MIT"), "license A");
  writeFileSync(join(dir, "LICENSE.Apache-2.0"), "license B");
  const text = collect();
  for (const fragment of ["fixture@1.0.0", "license A", "license B", "notice"]) {
    assert.ok(text.includes(fragment));
  }
  assert.doesNotMatch(text, /code/);
  writeFileSync(join(dir, "COPYING"), "");
  assert.throws(collect, /Missing third-party notice/);
});

test("the reviewed upstream text is independent of cwd and limited to one version", t => {
  const name = "react-remove-scroll-bar";
  assert.match(fixture(t, name, "2.3.8").collect(), /Copyright \(c\) 2025 Anton Korzunov/);
  assert.throws(fixture(t, name, "2.3.9").collect, /Missing license/);
});
