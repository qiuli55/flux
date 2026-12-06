import { strict as assert } from "node:assert";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { test } from "node:test";
import { launchNativeIde, nativeIdeRequest, resolveNativeIde } from "../dist/nativeIde.js";

const projectId = "55735e6b-8f0a-491b-9744-bd46c0099279";
const changeId = "d0900e55-08e1-4867-b26a-035edaa9e644";

test("native IDE selections accept UUIDs and leave workspace paths under desktop control", () => {
  assert.deepEqual(nativeIdeRequest({ projectId, changeId, workspaceRoot: "/different-root", taskId: null }), { projectId, changeId });
  assert.throws(() => nativeIdeRequest({ changeId: "../tasks" }), /标识无效/);
  assert.throws(() => nativeIdeRequest([]), /无法识别/);
});

test("launch hands off a real folder and isolated profile as arguments", { skip: process.platform === "win32" }, async (t) => {
  const root = await mkdtemp(join(tmpdir(), "flux-native-ide-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  const executable = join(root, "codium");
  const argsFile = join(root, "args.json");
  const workspaceRoot = join(root, "workspace with spaces");
  await mkdir(workspaceRoot);
  await writeFile(executable, `#!${process.execPath}\nrequire("node:fs").writeFileSync(${JSON.stringify(argsFile)}, JSON.stringify(process.argv.slice(2)));\n`, { mode: 0o700 });
  const options = { dataDir: root, repoRoot: root, resourcesDir: root, env: { FLUX_IDE_PATH: executable } };
  assert.equal(await resolveNativeIde(options), executable);
  await assert.rejects(launchNativeIde(options, workspaceRoot, "http://example.com:8000", {}), /本机/);
  await launchNativeIde(options, workspaceRoot, "http://127.0.0.1:9360", { projectId, changeId });

  const bridge = join(root, "desktop", "native-ide");
  const handoff = JSON.parse(await readFile(join(bridge, "handoff.json"), "utf8"));
  assert.equal(handoff.workspaceRoot, workspaceRoot);
  assert.equal(handoff.backendOrigin, "http://127.0.0.1:9360");
  assert.equal(handoff.changeId, changeId);
  let args;
  for (let count = 0; count < 100 && !args; count++) {
    args = await readFile(argsFile, "utf8").then(JSON.parse, () => undefined);
    if (!args) await delay(20);
  }
  assert.deepEqual(args, ["--user-data-dir", join(bridge, "profile"), "--reuse-window", workspaceRoot]);
});
