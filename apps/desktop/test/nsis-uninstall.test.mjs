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

test("Linux executable is named flux-desktop", () => {
  assert.match(builder, /^\s*executableName:\s*flux-desktop\s*$/m);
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

test("deb metadata supplies valid maintainer email, afterInstall script, and homepage", async () => {
  const debBlock = builder.match(/^deb:\n((?:[ \t].*\n?)*)/m)?.[1] ?? "";
  assert.match(debBlock, /^\s+maintainer:\s*Flux Contributors <[^<>\s]+@[^<>\s]+>\s*$/m);
  const afterInstall = debBlock.match(/^\s+afterInstall:\s*(\S+)\s*$/m)?.[1];
  assert.equal(afterInstall, "linux/after-install.sh");
  const script = await readDesktop(afterInstall);
  assert.match(script, /chmod 4755/);
  assert.match(script, /chrome-sandbox/);
  assert.match(script, /\/usr\/bin\/\$\{EXEC_NAME\}|\/usr\/bin\/flux-desktop/);
  assert.equal(pkg.homepage, "https://github.com/qiuli55/flux");
});

test("installer only supports per-current-user installation", () => {
  const macro = nsh.match(/!macro customInstallMode([\s\S]*?)!macroend/)?.[1];
  assert.ok(macro, "installer.nsh 应定义 customInstallMode");
  assert.match(macro, /StrCpy \$isForceCurrentInstall "1"/);
});

test("preInit refuses /allusers with exit code 3", () => {
  const macro = nsh.match(/!macro preInit([\s\S]*?)!macroend/)?.[1];
  assert.ok(macro, "installer.nsh 应定义 preInit");
  // 先切到正确的注册表视图，再读 HKLM。
  assert.match(macro, /check64BitAndSetRegView/);
  assert.match(macro, /\$\{GetParameters\} \$R0/);
  assert.match(macro, /\$\{GetOptions\} \$R0 "\/allusers" \$R1/);
  assert.match(nsh, /!define FLUX_EXIT_ALLUSERS_ARG 3/);
  assert.match(macro, /SetErrorLevel \$\{FLUX_EXIT_ALLUSERS_ARG\}/);
  assert.match(
    macro,
    /Flux 只支持为当前用户安装，不支持 \/allusers。请去掉 \/allusers 参数后重试。/,
  );
  // 静默安装不弹窗，直接以退出码结束。
  assert.match(macro, /\$\{if\} \$\{Silent\}/);
  assert.match(macro, /SetErrorLevel \$\{FLUX_EXIT_ALLUSERS_ARG\}[\s\S]*?Quit/);
});

test("preInit refuses a legacy all-users installation with exit code 4", () => {
  const macro = nsh.match(/!macro preInit([\s\S]*?)!macroend/)?.[1];
  assert.ok(macro);
  assert.match(macro, /ReadRegStr \$R2 HKLM "\$\{INSTALL_REGISTRY_KEY\}" InstallLocation/);
  assert.match(macro, /\$\{if\} \$R2 != ""/);
  assert.match(nsh, /!define FLUX_EXIT_LEGACY_ALLUSERS 4/);
  assert.match(macro, /SetErrorLevel \$\{FLUX_EXIT_LEGACY_ALLUSERS\}/);
  assert.match(macro, /检测到旧的所有用户安装，请先在 设置→应用 中卸载。/);
  assert.match(macro, /SetErrorLevel \$\{FLUX_EXIT_LEGACY_ALLUSERS\}[\s\S]*?Quit/);
  // 两个拒绝分支都同时覆盖交互（弹窗）和静默（不弹窗）路径。
  assert.equal([...macro.matchAll(/Quit/g)].length, 4);
});

test("preInit is compiled only into the installer and does not use customInit", () => {
  const macroIndex = nsh.indexOf("!macro preInit");
  assert.ok(macroIndex > 0);

  const guardIndex = nsh.lastIndexOf("!ifndef BUILD_UNINSTALLER", macroIndex);
  assert.ok(guardIndex >= 0 && guardIndex < macroIndex, "preInit 前应有 BUILD_UNINSTALLER 守卫");
  // 守卫与宏之间不能提前闭合，否则卸载器构建也会展开 preInit。
  assert.doesNotMatch(nsh.slice(guardIndex, macroIndex), /!endif/);

  const macroEnd = nsh.indexOf("!macroend", macroIndex);
  const closeIndex = nsh.indexOf("!endif", macroEnd);
  assert.ok(closeIndex > macroEnd, "宏结束后应闭合 BUILD_UNINSTALLER 块");

  // customInit 晚于 initMultiUser，不能用来做这件事。
  assert.doesNotMatch(nsh, /!macro customInit\b/);
});

test("interactive uninstall offers an unchecked, zh-CN data deletion checkbox", () => {
  assert.match(nsh, /!macro customUnWelcomePage/);
  assert.match(nsh, /同时删除 Flux 本地数据/);
  assert.match(nsh, /\$\{NSD_SetState\} \$DeleteFluxDataCheckbox \$\{BST_UNCHECKED\}/);
  assert.match(nsh, /UninstPage custom un\.FluxDeleteDataPageCreate un\.FluxDeleteDataPageLeave/);
  assert.match(nsh, /!macro customUnInit[\s\S]*?StrCpy \$DeleteFluxData "0"/);
});

test("checkbox page is gated on a current-user, non-elevated uninstall", () => {
  const page = nsh.match(/!macro customUnWelcomePage([\s\S]*?)!macroend/)?.[1];
  assert.ok(page);
  assert.match(page, /\$installMode == "CurrentUser"/);
  assert.match(page, /\$\{andIfNot\} \$\{UAC_IsInnerInstance\}/);
  assert.match(page, /本次卸载将保留本地数据/);
});

test("silent and upgrade uninstalls skip the welcome page and keep data", () => {
  const page = nsh.match(/!macro customUnWelcomePage([\s\S]*?)!macroend/)?.[1];
  assert.ok(page);
  assert.match(page, /\$\{if\} \$\{Silent\}/);
  assert.match(page, /\$\{orIf\} \$\{isUpdated\}/);
  assert.match(page, /StrCpy \$DeleteFluxData "0"/);
  assert.match(page, /Abort/);
});

test("uninstall removes exactly the three fixed directories through the safe helper", () => {
  const block = nsh.match(/!macro customUnInstall([\s\S]*?)!macroend/)?.[1];
  assert.ok(block);

  const pushes = [...block.matchAll(/Push\s+"([^"]+)"/g)].map((match) => match[1]);
  assert.deepEqual(pushes, ["$PROFILE\\.flux", "$APPDATA\\Flux", "$LOCALAPPDATA\\Flux"]);

  assert.match(block, /\$\{ifNot\} \$\{isUpdated\}/);
  assert.match(block, /\$\{ifNot\} \$\{Silent\}/);
  assert.match(block, /\$installMode == "CurrentUser"/);
  assert.match(block, /\$\{andIfNot\} \$\{UAC_IsInnerInstance\}/);
  assert.match(block, /SetShellVarContext current/);
  assert.equal([...block.matchAll(/Call un\.FluxSafeRemoveTree/g)].length, 3);
  assert.match(block, /非当前用户安装或以提权实例运行，跳过删除本地数据/);

  // No agent/tool config, custom data directory, updater directory, or wildcard.
  assert.doesNotMatch(block, /\.claude|\.codex|FLUX_DATA_DIR|flux-(?:desktop-)?updater/i);
  assert.doesNotMatch(nsh, /flux-(?:desktop-)?updater/i);
  assert.doesNotMatch(nsh, /RMDir\s+\/r/i);
});

test("safe delete avoids following junctions/symlinks and reports leftovers", () => {
  const fn = nsh.match(/Function un\.FluxSafeRemoveTree([\s\S]*?)FunctionEnd/)?.[1];
  assert.ok(fn);
  assert.match(fn, /GetFileAttributesW/);
  assert.match(fn, /0x400/);
  assert.match(nsh, /!define FLUX_RMDIR_CMD `[^`]*rmdir \/s \/q/);
  assert.match(fn, /\$\{FLUX_RMDIR_CMD\}/);
  // 顶层是链接时只用 RMDir（不带 /r）删链接本身。
  assert.match(fn, /RMDir "\$R9"/);
  assert.match(fn, /部分 Flux 本地数据未能删除：\$R9，请手动删除/);
});

test("rmdir target is passed through the environment, not inlined into cmd", () => {
  const fn = nsh.match(/Function un\.FluxSafeRemoveTree([\s\S]*?)FunctionEnd/)?.[1];
  assert.ok(fn);
  // cmd 即使在引号里也会展开 %VAR%：路径必须经环境变量传入，命令里只引用变量名。
  assert.match(fn, /SetEnvironmentVariableW\(w "FLUX_RMDIR_TARGET", w "\$R9"\)/);
  assert.match(fn, /nsExec::Exec '\$\{FLUX_RMDIR_CMD\} "%FLUX_RMDIR_TARGET%"'/);
  // 不再把 $R9 直接拼进 cmd 命令字符串。
  assert.doesNotMatch(fn, /nsExec::Exec[^\n]*\$R9/);
  // 用完清空，避免影响后续调用。
  assert.match(fn, /SetEnvironmentVariableW\(w "FLUX_RMDIR_TARGET", w ""\)/);
});

test("safe delete reads GetFileAttributesW output from $R8, not $8", () => {
  const fn = nsh.match(/Function un\.FluxSafeRemoveTree([\s\S]*?)FunctionEnd/)?.[1];
  assert.ok(fn);
  // System 插件的输出寄存器区分大小写：`.R8` 才是 $R8，`.r8` 是 $8。
  assert.match(fn, /kernel32::GetFileAttributesW\(w "\$R9"\)i \.R8/);
  assert.doesNotMatch(fn, /GetFileAttributesW\([^)]*\)i \.r8\b/);
  // 后续判断必须使用同一个寄存器。
  assert.match(fn, /IntCmpU \$R8 0xFFFFFFFF/);
});

test("find-backend checks nsExec exit code and validates PID is strictly numeric", () => {
  const macro = nsh.match(/!macro fluxFindBackendPid([\s\S]*?)!macroend/)?.[1];
  assert.ok(macro);
  assert.doesNotMatch(macro, /Pop\s+\$R1\b/);
  assert.match(macro, /Pop\s+\$R3\b/);
  assert.match(macro, /Pop\s+\$R0\b/);
  assert.match(macro, /\$\{if\} \$R3 != 0[\s\S]*?StrCpy \$R0 ""/);
  assert.match(macro, /StrLen \$1 \$R0/);
  assert.match(macro, /\$\{while\} \$0 < \$1/);
  assert.match(macro, /\$2 != "0"[\s\S]*?\$2 != "9"/);
});

test("find-backend passes the install directory through the environment", () => {
  const macro = nsh.match(/!macro fluxFindBackendPid([\s\S]*?)!macroend/)?.[1];
  assert.ok(macro);
  // $INSTDIR 不能拼进 PowerShell 字符串：引号/`$` 会破坏命令，改走环境变量。
  const execLine = macro.split("\n").find((line) => line.includes("nsExec::ExecToStack"));
  assert.ok(execLine, "宏里应有 nsExec::ExecToStack 调用");
  assert.doesNotMatch(execLine, /\$INSTDIR/);
  assert.match(macro, /SetEnvironmentVariableW\(w "FLUX_INSTDIR", w "\$INSTDIR"\)/);
  assert.match(macro, /\$\$env:FLUX_INSTDIR/);
  assert.doesNotMatch(macro, /[^$]\$env:FLUX_INSTDIR/);
});

test("safe delete helper is compiled only into the uninstaller", () => {
  const fnIndex = nsh.indexOf("Function un.FluxSafeRemoveTree");
  assert.ok(fnIndex > 0);

  const guardIndex = nsh.lastIndexOf("!ifdef BUILD_UNINSTALLER", fnIndex);
  assert.ok(guardIndex >= 0 && guardIndex < fnIndex, "函数前应有 BUILD_UNINSTALLER 守卫");
  // 守卫与函数之间不能已经闭合，否则函数仍会编进安装器。
  assert.doesNotMatch(nsh.slice(guardIndex, fnIndex), /!endif/);

  const fnEndIndex = nsh.indexOf("FunctionEnd", fnIndex);
  const closeIndex = nsh.indexOf("!endif", fnEndIndex);
  assert.ok(closeIndex > fnEndIndex, "函数结束后应闭合 BUILD_UNINSTALLER 块");
});

test("NSIS script avoids the unsupported DirExists LogicLib operator", () => {
  assert.doesNotMatch(nsh, /\$\{DirExists\}/);
});

test("backend is stopped only when running from this install directory", () => {
  const check = nsh.match(/!macro customCheckAppRunning([\s\S]*?)!macroend/)?.[1];
  assert.ok(check);
  assert.match(check, /_CHECK_APP_RUNNING/);
  assert.match(check, /fluxStopBackend/);

  // 只按安装目录路径匹配，绝不按进程名结束。
  assert.doesNotMatch(nsh, /taskkill\s+\/IM/i);
  assert.doesNotMatch(nsh, /\/IM\s+["']?flux-backend/i);
  assert.match(nsh, /Get-CimInstance Win32_Process/);
  assert.match(nsh, /Name='flux-backend\.exe'/);
  assert.match(nsh, /StartsWith\(\$\$d,/);
  assert.match(nsh, /taskkill \/PID \$R0/);
  assert.match(nsh, /Stop-Process -Id \$R0 -Force/);

  // PowerShell 不可用时用文件占用判断，提示手动结束，不按名杀。
  assert.match(nsh, /FileOpen \$R0 "\$\{FLUX_BACKEND_EXE\}" a/);
  assert.match(nsh, /未找到 PowerShell，无法按安装目录安全结束进程/);
  assert.match(nsh, /请手动结束该进程后重试卸载|请在任务管理器中结束该路径的 flux-backend\.exe 后重试/);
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
