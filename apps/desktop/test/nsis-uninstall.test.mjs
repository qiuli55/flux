import { strict as assert } from "node:assert";
import { readFile, stat } from "node:fs/promises";
import { test } from "node:test";

// Static checks for the Windows NSIS installer/uninstaller.  They can run on
// Linux because they only read the checked-in configuration and script.

const desktopRoot = new URL("../", import.meta.url);
const readDesktop = (path) => readFile(new URL(path, desktopRoot), "utf8");

const builder = await readDesktop("electron-builder.yml");
const nsh = await readDesktop("nsis/installer.nsh");
const pkg = JSON.parse(await readDesktop("package.json"));

test("NSIS keeps the assisted per-user installer and disables built-in data deletion", () => {
  assert.match(builder, /^\s*oneClick:\s*false\s*$/m);
  assert.match(builder, /^\s*perMachine:\s*false\s*$/m);
  assert.match(builder, /^\s*allowToChangeInstallationDirectory:\s*true\s*$/m);
  assert.match(builder, /^\s*deleteAppDataOnUninstall:\s*false\s*$/m);
  assert.match(builder, /^\s*installerLanguages:\s*\n\s*-\s*zh_CN\s*$/m);
  assert.match(builder, /^\s*language:\s*["']?2052["']?\s*$/m);
});

test("NSIS include points at the checked-in custom script", async () => {
  const include = builder.match(/^\s*include:\s*(\S+)\s*$/m)?.[1];
  assert.equal(include, "nsis/installer.nsh");
  assert.ok((await stat(new URL(include, desktopRoot))).isFile());
});

test("package.json author carries a name so NSIS writes Publisher", () => {
  assert.equal(typeof pkg.author, "object");
  assert.equal(pkg.author.name, "Flux contributors");
});

test("deb metadata supplies the maintainer and homepage FpmTarget requires", () => {
  const debBlock = builder.match(/^deb:\n((?:[ \t].*\n?)*)/m)?.[1] ?? "";
  assert.match(debBlock, /^\s+maintainer:\s*Flux contributors\s*$/m);
  assert.equal(pkg.homepage, "https://github.com/qiuli55/flux");
});

test("interactive uninstall offers an unchecked, zh-CN data deletion checkbox", () => {
  assert.match(nsh, /!macro customUnWelcomePage/);
  assert.match(nsh, /同时删除 Flux 本地数据/);
  assert.match(nsh, /\$\{NSD_SetState\} \$DeleteFluxDataCheckbox \$\{BST_UNCHECKED\}/);
  assert.match(nsh, /UninstPage custom un\.FluxDeleteDataPageCreate un\.FluxDeleteDataPageLeave/);
  assert.match(nsh, /!macro customUnInit[\s\S]*?StrCpy \$DeleteFluxData "0"/);
});

test("silent and upgrade uninstalls skip the welcome page and keep data", () => {
  const page = nsh.match(/!macro customUnWelcomePage([\s\S]*?)!macroend/)?.[1];
  assert.ok(page);
  assert.match(page, /\$\{if\} \$\{Silent\}/);
  assert.match(page, /\$\{orIf\} \$\{isUpdated\}/);
  assert.match(page, /StrCpy \$DeleteFluxData "0"/);
  assert.match(page, /Abort/);
});

test("uninstall removes exactly the three fixed Flux data directories, never on silent/upgrade", () => {
  const removals = [...nsh.matchAll(/RMDir\s+\/r\s+"([^"]+)"/gi)].map((match) => match[1]);
  assert.deepEqual(removals, ["$PROFILE\\.flux", "$APPDATA\\Flux", "$LOCALAPPDATA\\Flux"]);

  const block = nsh.match(/!macro customUnInstall([\s\S]*?)!macroend/)?.[1];
  assert.ok(block);
  assert.match(block, /\$\{ifNot\} \$\{isUpdated\}/);
  assert.match(block, /\$\{ifNot\} \$\{Silent\}/);
  assert.match(block, /RMDir \/r "\$PROFILE\\\.flux"/);
  assert.match(block, /RMDir \/r "\$APPDATA\\Flux"/);
  assert.match(block, /RMDir \/r "\$LOCALAPPDATA\\Flux"/);

  // No agent/tool config, custom data directory, updater directory, or wildcard.
  assert.doesNotMatch(block, /\.claude|\.codex|FLUX_DATA_DIR|flux-(?:desktop-)?updater/i);
  assert.doesNotMatch(nsh, /flux-(?:desktop-)?updater/i);
  assert.doesNotMatch(nsh, /RMDir\s+\/r\s+"[^"]*\*/i);
});

test("main executable and bundled backend are closed before files are removed", () => {
  const check = nsh.match(/!macro customCheckAppRunning([\s\S]*?)!macroend/)?.[1];
  assert.ok(check);
  assert.match(check, /_CHECK_APP_RUNNING/);
  assert.match(check, /fluxStopBackend/);
  assert.match(nsh, /"flux-backend\.exe"/);
  assert.match(nsh, /taskkill \/IM "flux-backend\.exe"/);
  assert.match(nsh, /taskkill \/F \/IM "flux-backend\.exe"/);
  assert.match(nsh, /请手动结束该进程后重试卸载/);
});

test("start menu gets an uninstall shortcut that is removed on uninstall", () => {
  assert.match(nsh, /CreateShortCut "\$SMPROGRAMS\\卸载 Flux\.lnk"/);
  assert.match(nsh, /Delete "\$SMPROGRAMS\\卸载 Flux\.lnk"/);
});

test("Linux icon set and automated deb upload remain in place", async () => {
  for (const size of [16, 24, 32, 48, 64, 128, 256, 512]) {
    assert.ok(
      (await stat(new URL(`resources/icons/linux/${size}x${size}.png`, desktopRoot))).isFile(),
      `${size}x${size}.png`,
    );
  }
  const workflow = await readFile(
    new URL("../../.github/workflows/desktop-electron.yml", desktopRoot),
    "utf8",
  );
  assert.match(workflow, /apps\/desktop\/release\/\*\.deb/);
});
