import { strict as assert } from "node:assert";
import { access, mkdir, mkdtemp } from "node:fs/promises";
import { join, resolve, dirname, relative, isAbsolute } from "node:path";
import { fileURLToPath } from "node:url";
import { _electron, chromium } from "playwright-core";
import electronPath from "electron";
import { captureDesktop } from "./capture.mjs";

const appDir = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const browserCandidates = process.env.FLUX_SMOKE_BROWSER
  ? [process.env.FLUX_SMOKE_BROWSER]
  : process.platform === "win32"
    ? [
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        "C:/Program Files/Google/Chrome/Application/chrome.exe",
      ]
    : process.platform === "darwin"
      ? ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
      : [
          "/usr/bin/google-chrome",
          "/usr/bin/chromium",
          "/usr/bin/chromium-browser",
        ];
let browserPath;
for (const candidate of browserCandidates) {
  try {
    await access(candidate);
    browserPath = candidate;
    break;
  } catch {}
}
assert.ok(
  browserPath,
  "Set FLUX_SMOKE_BROWSER to an installed Chrome/Chromium/Edge executable.",
);
const artifacts = join(appDir, "artifacts", "interface");
await mkdir(artifacts, { recursive: true });
const dataDir = await mkdtemp(join(artifacts, "data-"));
const app = await _electron.launch({
  executablePath: electronPath,
  args: [appDir, "--disable-features=CalculateNativeWinOcclusion"],
  env: {
    ...process.env,
    FLUX_DATA_DIR: dataDir,
    FLUX_CLOUD_LOGIN_REQUIRED: "0",
    FLUX_LOG_LEVEL: "WARNING",
    // Windows 的默认 shell 是 PowerShell：PSReadLine 会把交互输入写进开发者真实的
    // ConsoleHost_history.txt。测试改用 cmd，既不污染本机历史，输出也更稳定。
    ...(process.platform === "win32" ? { FLUX_HUMAN_TERMINAL_SHELL: "cmd.exe" } : {}),
  },
  timeout: 60_000,
});
const errors = [];
const responses = [];
let page;
try {
  page = await app.firstWindow();
  await app.evaluate(({ BrowserWindow }) => {
    const window = BrowserWindow.getAllWindows()[0];
    window.webContents.setBackgroundThrottling(false);
    window.setMinimumSize(360, 480);
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("response", (response) => {
    // This smoke workspace starts as a plain folder, so Git reports no repository.
    if (response.status() === 409 && new URL(response.url()).pathname === "/api/v1/git/status") return;
    if (response.status() >= 400)
      responses.push(`${response.status()} ${response.url()}`);
  });
  await page.waitForURL(/\/solo$/, { timeout: 120_000 });
  // Renderer navigation now overlaps migrations; wait for gated workspace readiness.
  await page.locator(".fx-root").waitFor({ timeout: 120_000 });
  const origin = new URL(page.url()).origin;
  const ready = async () => {
    await page.locator(".fx-view-enter:visible").waitFor();
    await page.waitForFunction(() => {
      const content = [...document.querySelectorAll(".fx-view-enter")].find((item) => item.getClientRects().length > 0);
      return (
        content &&
        getComputedStyle(content).opacity === "1" &&
        ![...document.querySelectorAll('[aria-busy="true"]')].some(
          (item) => item.getBoundingClientRect().height > 0,
        )
      );
    });
    assert.equal(
      await page.getByText("页面暂时无法打开", { exact: true }).count(),
      0,
    );
  };
  const visit = async (path, name) => {
    await page.goto(`${origin}/${path}`);
    await ready();
    await captureDesktop(app, join(artifacts, `${name}.png`));
    console.log(`Rendered ${path}`);
  };
  const description = "检查任务导航与对话上下文";
  const created = await page.request.post(`${origin}/api/v1/tasks`, {
    data: { description, start: false },
  });
  assert.equal(created.ok(), true, await created.text());
  await visit("overview", "overview");
  await page.getByRole("button", { name: new RegExp(description) }).click();
  await page.waitForURL(/\/solo$/);
  await ready();
  await page.getByRole("heading", { name: description, exact: true }).waitFor();
  await captureDesktop(app, join(artifacts, "execution.png"));
  const openTools = () => page.getByRole("button", { name: "工具与上下文", exact: true }).click();
  await openTools();
  const tools = page.getByRole("dialog", { name: "工具与上下文" });
  await tools.waitFor();
  await tools.getByRole("button", { name: /插件市场/ }).click();
  await tools.getByText("还没有导入任何插件能力。", { exact: false }).waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await page.getByRole("dialog").count(), 0);
  await openTools();
  await tools.getByText("还没有导入任何插件能力。", { exact: false }).waitFor();
  await page.keyboard.press("Escape");
  const mode = page.getByRole("navigation", { name: "工作模式" });
  const draft = page.getByRole("textbox", { name: "任务需求或补充说明" });
  await draft.fill("切回 Solo 时保留的草稿");
  await mode.getByRole("button", { name: "IDE" }).click();
  await page.waitForURL(/\/ide$/);
  await page.getByRole("navigation", { name: "IDE 工具" }).waitFor();
  assert.equal(await page.locator(".flx-topbar").getByText("终端", { exact: true }).count(), 0);
  await mode.getByRole("button", { name: "Solo" }).click();
  await page.getByRole("heading", { name: description, exact: true }).waitFor();
  assert.equal(await draft.inputValue(), "切回 Solo 时保留的草稿");
  await visit("tasks", "tasks");
  await page.getByRole("button", { name: "新建任务", exact: true }).click();
  await page.getByRole("dialog", { name: "创建新 Bot" }).waitFor();
  await captureDesktop(app, join(artifacts, "create-task.png"));
  await page.keyboard.press("Escape");
  for (const [route, sections] of [
    ["assistant", ["tickets", "events", "reports", "settings"]],
    ["skills", ["all", "agent", "skill", "connector"]],
    ["billing", ["plans", "prices", "runs"]],
    ["diagnostics", ["health", "runtime", "installations"]],
    ["settings", ["appearance", "workspace", "keys", "about"]],
  ])
    for (const section of sections)
      await visit(`${route}?section=${section}`, `${route}-${section}`);
  await page.getByRole("button", { name: "重置", exact: true }).click();
  await page.getByRole("dialog", { name: "重置界面偏好" }).waitFor();
  await page.keyboard.press("Escape");
  assert.equal(
    await page
      .getByRole("button", { name: "重置", exact: true })
      .evaluate((button) => button === document.activeElement),
    true,
  );
  await page.getByRole("button", { name: "切换深色主题", exact: true }).click();
  assert.equal(
    await page.evaluate(() => document.documentElement.dataset.theme),
    "dark",
  );
  await captureDesktop(app, join(artifacts, "settings-dark.png"));
  await page.getByRole("button", { name: "切换浅色主题", exact: true }).click();
  // Exercise only files in this smoke run's isolated workspace.
  const rootResult = await (
    await page.request.get(`${origin}/api/v1/workspace/root`)
  ).json();
  const relativeRoot = relative(dataDir, rootResult.data.root);
  assert.equal(
    isAbsolute(relativeRoot) || relativeRoot.startsWith(".."),
    false,
  );
  const projectResult = await page.request.post(`${origin}/api/v1/projects`, {
    data: { name: "Interface smoke", repository: null },
  });
  assert.equal(projectResult.ok(), true, await projectResult.text());
  const project = (await projectResult.json()).data;
  const fileResult = await page.request.post(
    `${origin}/api/v1/projects/${project.id}/files/file`,
    {
      headers: { "X-Flux-Desktop": "1" },
      data: {
        path: "ui-smoke.ts",
        content: 'export const workspace = "Flux";\n',
      },
    },
  );
  assert.equal(fileResult.ok(), true, await fileResult.text());
  await visit("ide", "code");
  const file = page
    .locator(".t-row.is-file")
    .filter({ hasText: "ui-smoke.ts" });
  await file.waitFor();
  await file.click();
  await page.locator(".monaco-editor .view-lines").waitFor();
  await captureDesktop(app, join(artifacts, "code-editor.png"));
  await file.focus();
  await page.keyboard.press("Shift+F10");
  await page.getByRole("menuitem", { name: "重命名", exact: true }).click();
  const rename = page.getByRole("dialog", { name: "重命名", exact: true });
  await rename.getByRole("textbox", { name: /新名称/ }).fill("ui-renamed.ts");
  const modalWidths = await rename.evaluate((dialog) => ({
    outer: dialog.clientWidth,
    body: dialog.querySelector(".fx-modal-body").clientWidth,
  }));
  assert.ok(
    modalWidths.body >= modalWidths.outer - 4,
    "Dialog contents should fill the available width.",
  );
  await captureDesktop(app, join(artifacts, "file-rename.png"));
  await rename.getByRole("button", { name: "保存", exact: true }).click();
  const renamed = page
    .locator(".t-row.is-file")
    .filter({ hasText: "ui-renamed.ts" });
  await renamed.waitFor();
  await renamed.click({ button: "right" });
  await page.getByRole("menuitem", { name: "删除", exact: true }).click();
  await page
    .getByRole("dialog", { name: "删除", exact: true })
    .getByRole("button", { name: "确认删除", exact: true })
    .click();
  await renamed.waitFor({ state: "detached" });
  await page.locator(".flux-workspace-trigger").click();
  await page.getByRole("button", { name: /打开本地文件夹/ }).waitFor();
  await page.keyboard.press("Escape");
  await page.locator(".human-terminal-trigger").click();
  await page.getByRole("button", { name: "Agent 终端", exact: true }).click();
  const terminal = page.getByRole("dialog", {
    name: "Agent Terminal",
    exact: true,
  });
  await terminal
    .getByRole("textbox", { name: "终端命令", exact: true })
    .waitFor();
  await terminal
    .getByRole("textbox", { name: "终端命令", exact: true })
    .fill("echo flux-interface-check");
  await terminal.getByRole("button", { name: "执行", exact: true }).click();
  await terminal
    .locator(".tw-out")
    .filter({ hasText: "flux-interface-check" })
    .waitFor();
  assert.equal(
    await terminal
      .getByRole("textbox", { name: "终端命令", exact: true })
      .evaluate((input) => input === document.activeElement),
    true,
  );
  await captureDesktop(app, join(artifacts, "agent-terminal.png"));
  await page.keyboard.press("Escape");
  await terminal.waitFor({ state: "hidden" });

  // Human Terminal：真实 OS 伪终端（Windows ConPTY / POSIX pty），经 Electron 的 WS 代理。
  // 命令串里没有完整的 marker——断言命中说明命令真的被执行了，而不是只被回显。
  const humanMarker = "flux-human-pty-check";
  await page.locator(".human-terminal.is-active").waitFor();
  await page
    .locator(".human-terminal .ht-statusbar .is-connected")
    .waitFor({ timeout: 30_000 });
  const paneRows = page.locator(".ht-pane.is-focused .xterm-rows");
  // 等提示符出现再输入：shell 启动前的按键可能被 PSReadLine 之类的前台程序吞掉。
  await paneRows.filter({ hasText: process.platform === "win32" ? ">" : /[$#%>]/ }).waitFor({ timeout: 30_000 });
  await page.locator(".ht-pane.is-focused .xterm-helper-textarea").focus();
  await page.keyboard.insertText(
    process.platform === "win32"
      ? "echo flux-human-pty-che^ck"
      : "echo flux-human-pty-che''ck",
  );
  await page.keyboard.press("Enter");
  await paneRows.filter({ hasText: humanMarker }).waitFor({ timeout: 30_000 });
  await captureDesktop(app, join(artifacts, "human-terminal.png"));
  await page
    .locator(".human-terminal")
    .getByRole("button", { name: "停止", exact: true })
    .click();
  await page
    .locator(".human-terminal .ht-statusbar")
    .filter({ hasText: "未连接" })
    .waitFor({ timeout: 20_000 });

  await page.getByRole("button", { name: "搜索页面或命令" }).click();
  await page.getByRole("dialog", { name: "命令面板" }).waitFor();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 960, height: 760 });
  await visit("solo", "execution-narrow");
  await openTools();
  await page.getByRole("dialog", { name: "工具与上下文" }).waitFor();
  await captureDesktop(app, join(artifacts, "tools-narrow.png"));
  await page.keyboard.press("Escape");
  await mode.getByRole("button", { name: "IDE" }).click();
  const aiToggle = page.getByRole("button", { name: "Flux AI 对话", exact: true });
  await aiToggle.waitFor();
  assert.equal(await aiToggle.getAttribute("aria-pressed"), "false");
  await aiToggle.click();
  await page.getByRole("textbox", { name: "Agent 指令" }).waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await aiToggle.getAttribute("aria-pressed"), "false");
  await page.setViewportSize({ width: 600, height: 820 });
  await visit("overview", "overview-narrow");
  await page.getByRole("button", { name: "打开导航", exact: true }).click();
  await page.keyboard.press("Escape");
  assert.equal(
    await page
      .getByRole("button", { name: "打开导航", exact: true })
      .evaluate((button) => button === document.activeElement),
    true,
  );
  await page.getByRole("button", { name: "打开导航", exact: true }).click();
  await page.getByRole("button", { name: "设置", exact: true }).click();
  await page.waitForURL(/\/settings$/);
  await ready();
  await captureDesktop(app, join(artifacts, "settings-narrow.png"));
  await page.getByRole("button", { name: "密钥库", exact: true }).click();
  await ready();
  await page.getByRole("button", { name: "添加密钥", exact: true }).click();
  const keyForm = page.getByRole("dialog", { name: "添加密钥", exact: true });
  await keyForm.getByRole("textbox", { name: /名称/ }).fill("界面检查，不保存");
  await keyForm
    .getByRole("combobox", { name: "供应商", exact: true })
    .selectOption("openai_compatible");
  await keyForm
    .getByRole("combobox", { name: "wire_api", exact: true })
    .waitFor();
  const keyBounds = await keyForm.boundingBox();
  assert.ok(keyBounds.x >= 0 && keyBounds.x + keyBounds.width <= 600);
  assert.ok(keyBounds.y >= 0 && keyBounds.y + keyBounds.height <= 820);
  await captureDesktop(app, join(artifacts, "keys-form-narrow.png"));
  await page.keyboard.press("Escape");
  await keyForm.waitFor({ state: "hidden" });
  assert.equal(
    await page
      .getByRole("button", { name: "添加密钥", exact: true })
      .evaluate((button) => button === document.activeElement),
    true,
  );
  const browser = await chromium.launch({
    executablePath: browserPath,
    headless: true,
  });
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
    });
    await context.setDefaultTimeout(30_000);
    await context.addCookies(await app.context().cookies());
    const web = await context.newPage();
    await web.emulateMedia({ reducedMotion: "reduce" });
    web.on("pageerror", (error) => errors.push(`Web: ${error.message}`));
    for (const route of [
      "overview",
      "solo",
      "ide",
      "tasks",
      "assistant",
      "skills",
      "billing",
      "diagnostics",
      "settings?section=keys",
    ]) {
      await web.goto(`${origin}/${route}`);
      await web.locator(".fx-view-enter").waitFor();
      assert.equal(
        await web.evaluate(() => typeof window.fluxDesktop),
        "undefined",
      );
      await web.waitForFunction(
        () =>
          getComputedStyle(document.querySelector(".fx-view-enter")).opacity ===
          "1",
      );
      await web.screenshot({
        path: join(artifacts, `web-${route.split("?")[0]}.png`),
        animations: "disabled",
      });
    }
    await web.setViewportSize({ width: 600, height: 820 });
    await web.goto(`${origin}/solo`);
    await web.locator(".fx-view-enter").waitFor();
    await web.screenshot({ path: join(artifacts, "web-execution-narrow.png") });
    await web.setViewportSize({ width: 800, height: 820 });
    await web.reload();
    await web.locator(".m-tabbar").waitFor();
    await web.screenshot({
      path: join(artifacts, "web-execution-medium.png"),
      animations: "disabled",
    });
  } finally {
    await browser.close();
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(responses, []);
  console.log(
    JSON.stringify(
      {
        result: "passed",
        backend: "real FastAPI",
        routes: 9,
        secondarySections: 18,
        artifacts,
        dataDir,
      },
      null,
      2,
    ),
  );
} catch (error) {
  if (page)
    await captureDesktop(app, join(artifacts, "failure.png")).catch(
      () => undefined,
    );
  console.error({ errors, responses });
  throw error;
} finally {
  await app.close();
}
