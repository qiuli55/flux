import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { _electron } from "playwright-core";

const appDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const executable = process.env.FLUX_SMOKE_EXECUTABLE;
const electron = executable ?? (await import("electron")).default;
const data = await mkdtemp(join(tmpdir(), "flux-embedded-"));
const workspace = join(data, "workspace");
await mkdir(workspace);
await writeFile(join(workspace, "sample.txt"), "Flux workbench smoke\n");
const app = await _electron.launch({
  executablePath: electron,
  args: [...(executable ? [] : [appDir]), "--disable-features=CalculateNativeWinOcclusion"],
  env: {
    ...process.env,
    FLUX_DATA_DIR: data,
    FLUX_WORKSPACE_ROOT: workspace,
    FLUX_CLOUD_LOGIN_REQUIRED: "0",
    FLUX_HUMAN_TERMINAL_SHELL: process.platform === "win32" ? "cmd.exe" : "/bin/bash",
  },
  timeout: 60_000,
});

try {
  const flux = await app.firstWindow();
  const ptyFrames = [];
  flux.on("websocket", (socket) => {
    if (!socket.url().includes("terminal")) return;
    const sessionId = socket.url().match(/sessions\/([^/]+)\/ws/)?.[1];
    const record = (direction, payload) => {
      ptyFrames.push({ sessionId, direction, payload: String(payload).slice(0, 4000) });
    };
    socket.on("framesent", ({ payload }) => record("sent", payload));
    socket.on("framereceived", ({ payload }) => record("received", payload));
    socket.on("socketerror", (error) => record("socketerror", error));
    socket.on("close", () => record("close", ""));
  });
  await flux.locator(".flx-mode-switch").waitFor({ timeout: 120_000 });
  const origin = new URL(flux.url()).origin;
  const create = async (route, body) => {
    const response = await flux.request.post(`${origin}/api/v1/${route}`, { data: body });
    assert.ok(response.ok(), await response.text());
    return (await response.json()).data;
  };
  const project = await create("projects", { name: "Packaged Flux workspace" });
  await create("tasks", { description: "同窗 IDE 实机验收", project_id: project.id, start: false });
  await flux.reload();
  await flux.getByRole("button", { name: /同窗 IDE 实机验收/ }).click();
  const draft = flux.getByRole("textbox", { name: "任务需求或补充说明" });
  await draft.fill("保留的 Solo 草稿");
  const modes = flux.getByRole("navigation", { name: "工作模式" });
  await modes.getByRole("button", { name: "IDE", exact: true }).click();
  await flux.getByRole("button", { name: "打开工作台导航", exact: true }).click();
  await flux.getByRole("menuitem", { name: "打开同窗 IDE", exact: true }).click();

  let workbench;
  for (let attempt = 0; !workbench && attempt < 100; attempt++) {
    workbench = app.context().pages().find((page) => page !== flux && page.url().includes("folder="));
    if (!workbench) await delay(250);
  }
  assert.ok(workbench, `Missing embedded Code - OSS workbench: ${await flux.locator(".ide-embedded-surface").innerText()}`);
  await workbench.locator(".monaco-workbench").waitFor({ timeout: 45_000 });
  const trust = workbench.getByRole("button", { name: /Yes, I trust the authors/i });
  const restrictedMode = workbench.getByText("Restricted Mode", { exact: true }).last();
  const taskTab = workbench.locator(".tab").filter({ hasText: "同窗 IDE 实机验收" });
  try {
    await trust.or(restrictedMode).or(taskTab).filter({ visible: true }).first().waitFor({ timeout: 45_000 });
  } catch (error) {
    const screenshot = process.env.FLUX_SMOKE_SCREENSHOT;
    if (screenshot) await workbench.screenshot({ path: screenshot, timeout: 5_000 }).catch(() => {});
    throw error;
  }
  if (await trust.isVisible()) {
    await trust.click();
  } else if (await restrictedMode.isVisible()) {
    await restrictedMode.click();
    await workbench.getByRole("button", { name: "Trust", exact: true }).click();
    const trustEditor = workbench.locator(".monaco-modal-editor-block");
    if (await trustEditor.isVisible()) await trustEditor.locator(".modal-editor-action-container .codicon-close").click();
  }
  const file = workbench.getByText("sample.txt", { exact: true }).first();
  await file.dblclick({ timeout: 30_000 });
  const fileTab = workbench.locator(".tab").filter({ hasText: "sample.txt" });
  await fileTab.waitFor();
  await taskTab.waitFor({ timeout: 30_000 });
  await workbench.locator(".part.auxiliarybar").waitFor({ state: "hidden" });
  const fileGroup = fileTab.locator("xpath=ancestor::*[contains(@class, 'editor-group-container')][1]");
  const taskGroup = taskTab.locator("xpath=ancestor::*[contains(@class, 'editor-group-container')][1]");
  assert.ok((await taskGroup.boundingBox()).x > (await fileGroup.boundingBox()).x, "The Flux conversation should open to the right of the editor");
  await workbench.keyboard.press("Control+Shift+P");
  const command = workbench.locator(".quick-input-widget input");
  await command.fill(">Terminal: Create New Terminal");
  await command.press("Enter");
  await workbench.locator(".part.panel .terminal-wrapper .xterm").waitFor();
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), 1);
  await modes.getByRole("button", { name: "Solo", exact: true }).click();
  assert.equal(await draft.inputValue(), "保留的 Solo 草稿");
  await modes.getByRole("button", { name: "IDE", exact: true }).click();
  await flux.getByRole("button", { name: "打开工作台导航", exact: true }).click();
  await flux.getByRole("menuitem", { name: "Flux 审核界面", exact: true }).waitFor();
  assert.equal(workbench.isClosed(), false);
  assert.equal(await workbench.locator(".tab").filter({ hasText: "sample.txt" }).count(), 1);

  await flux.getByRole("menuitem", { name: "Flux 审核界面", exact: true }).click();
  await flux.getByRole("button", { name: "终端", exact: true }).click();
  await flux.locator(".ht-statusbar .is-connected").waitFor();
  const rows = flux.locator(".ht-pane.is-focused .xterm-rows");
  await rows.filter({ hasText: process.platform === "win32" ? ">" : /[$#%>]/ }).waitFor();
  const resizer = flux.locator(".ide-bottom.has-human-terminal .bp-resizer");
  const resizerBox = await resizer.boundingBox();
  assert.ok(resizerBox, "The human terminal resizer should be visible");
  const resizerX = resizerBox.x + resizerBox.width / 2;
  const resizerY = resizerBox.y + resizerBox.height / 2;
  await flux.mouse.move(resizerX, resizerY);
  await flux.mouse.down();
  await flux.mouse.move(resizerX, resizerY - 180, { steps: 8 });
  await flux.mouse.up();
  const windows = process.platform === "win32";
  const terminalInput = flux.locator(".ht-pane.is-focused .xterm-helper-textarea");
  await rows.click({ position: { x: 10, y: 8 } });
  await terminalInput.focus();
  // Type real keyboard events in Windows, where insertText can arrive as one IME event.
  if (windows) await terminalInput.pressSequentially("set /a 2197+9361");
  else await flux.keyboard.insertText("echo flux-packaged-pty-o''k");
  await flux.keyboard.press("Enter");
  try {
    await rows.filter({ hasText: windows ? "11558" : "flux-packaged-pty-ok" }).waitFor();
  } catch (error) {
    const screenshot = process.env.FLUX_SMOKE_SCREENSHOT;
    if (screenshot) await flux.screenshot({ path: screenshot, timeout: 5_000 }).catch(() => {});
    const sessionResponse = await flux.request.get(`${origin}/api/v1/terminal/pty/sessions`);
    const diagnostics = {
      rows: await rows.innerText(),
      status: await flux.locator(".human-terminal .ht-statusbar").innerText(),
      errors: await flux.locator(".human-terminal .ht-error").allInnerTexts(),
      sessions: await sessionResponse.json(),
      desktop: await flux.evaluate(() => window.fluxDesktop.getState()),
      frames: ptyFrames,
    };
    console.error("Flux PTY diagnostics:", JSON.stringify(diagnostics, null, 2));
    console.error("Flux window focus:", await app.evaluate(({ BrowserWindow }) => {
      const window = BrowserWindow.getAllWindows()[0];
      return { window: window.isFocused(), workbench: window.webContents.isFocused() };
    }));
    if (process.env.FLUX_SMOKE_DIAGNOSTICS) {
      const directory = process.env.FLUX_SMOKE_DIAGNOSTICS;
      await mkdir(directory, { recursive: true });
      await writeFile(join(directory, "pty-diagnostics.json"), JSON.stringify(diagnostics, null, 2));
      await cp(join(data, "logs"), join(directory, "backend-logs"), { recursive: true }).catch(() => {});
    }
    throw error;
  }
  console.log("Same-window editor, right-side task conversation, bottom terminal, Solo draft and Flux PTY passed.");
} finally {
  await app.close();
}
