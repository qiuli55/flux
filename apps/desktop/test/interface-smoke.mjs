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
    FLUX_DEFAULT_PROVIDER: "local",
    FLUX_MEMORY_CLOUD_SYNC: "0",
    FLUX_BILLING_CLOUD_SYNC: "0",
    FLUX_CONTEXT_CLOUD_SYNC: "0",
    FLUX_LOG_LEVEL: "WARNING",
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
  await page.getByRole("button", { name: "工具与上下文", exact: true }).click();
  const tools = page.getByRole("dialog", { name: "工具与上下文" });
  await tools.waitFor();
  await tools.getByRole("button", { name: /插件市场/ }).click();
  await tools.getByText("还没有导入任何插件能力。", { exact: false }).waitFor();
  await page.keyboard.press("Escape");
  assert.equal(await page.getByRole("dialog").count(), 0);
  await page.getByRole("button", { name: "工具与上下文", exact: true }).click();
  await tools.getByText("还没有导入任何插件能力。", { exact: false }).waitFor();
  await page.keyboard.press("Escape");
  await visit("tasks", "tasks");
  await page.getByRole("button", { name: "新建任务", exact: true }).click();
  const message = page.getByRole("textbox", { name: "任务需求或补充说明" });
  await message.waitFor();
  assert.equal(await message.inputValue(), "");
  assert.equal(await page.getByRole("dialog").count(), 0);
  const draftTitle = "普通对话回归";
  const initialTasks = await (await page.request.get(`${origin}/api/v1/tasks`)).json();
  assert.equal(initialTasks.data.length, 1);
  await message.fill(draftTitle);
  await message.press("Shift+Enter");
  await message.press("End");
  await page.keyboard.insertText("第二行");
  assert.equal(await message.inputValue(), `${draftTitle}\n第二行`);
  await captureDesktop(app, join(artifacts, "new-conversation.png"));
  assert.equal(await page.getByRole("tab", { name: "流水线" }).count(), 0);
  assert.equal(await page.getByText("需求确认 · 六维度", { exact: true }).count(), 0);
  // The backend runtime integration is tested with a fake DSH harness in pytest.
  // Keep the desktop UI smoke offline and check the actual renderer request here.
  const directTurn = "**/api/v1/tasks/*/continue";
  await page.route(directTurn, async (route) => {
    const body = route.request().postDataJSON();
    assert.equal(body.begin_if_pending, true);
    assert.equal(body.content, `${draftTitle}\n第二行`);
    assert.equal(typeof body.request_id, "string");
    const url = route.request().url().replace(/\/continue$/, "");
    const result = await (await page.request.get(url)).json();
    await route.fulfill({ json: { success: true, data: { task: result.data, messages: [] } } });
  }, { times: 1 });
  const directRequest = page.waitForRequest((request) => /\/tasks\/[^/]+\/continue$/.test(request.url()));
  await page.getByRole("button", { name: "发送消息" }).click();
  await directRequest;
  await page.getByRole("heading", { name: draftTitle, exact: true }).waitFor();
  const tasks = await (await page.request.get(`${origin}/api/v1/tasks`)).json();
  assert.equal(tasks.data.length, 2);
  const newTask = tasks.data.find((task) => task.description === `${draftTitle}\n第二行`);
  assert.ok(newTask);
  assert.equal(newTask.bot_name, null);
  await page.getByRole("button", { name: "查看当前对话用量" }).click();
  await page.getByRole("region", { name: "对话用量详情" }).waitFor();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "账户与设置" }).click();
  await page.getByRole("button", { name: "设置", exact: true }).click();
  await page.waitForURL(/\/settings$/);
  await visit("solo", "install-entry");
  await page.getByRole("button", { name: "安装 Agent", exact: true }).click();
  await page.waitForURL(/\/skills$/);
  await page.getByRole("strong").filter({ hasText: "安装与接入 Agent" }).waitFor();
  await page.getByRole("button", { name: "扫描导入" }).click();
  await page.getByRole("dialog", { name: "扫描结果" }).waitFor();
  await page.getByRole("button", { name: "完成", exact: true }).click();
  await page.getByRole("button", { name: "配置模型" }).click();
  await page.waitForURL(/\/settings\?section=keys$/);
  await page.getByRole("button", { name: "添加密钥" }).click();
  const configForm = page.getByRole("dialog", { name: "添加密钥" });
  await configForm.getByLabel("名称").fill("QA DeepSeek");
  await configForm.getByLabel("供应商").selectOption("deepseek");
  await configForm.getByLabel("API Key").fill("smoke-test-placeholder");
  await configForm.getByLabel("模型（每行一个）").fill("qa-model");
  await configForm.getByRole("button", { name: "创建", exact: true }).click();
  await configForm.waitFor({ state: "hidden" });
  await page.goto(`${origin}/solo`);
  await ready();
  const model = page.getByRole("combobox", { name: "选择模型" });
  await model.getByRole("option", { name: "qa-model · QA DeepSeek" }).waitFor({ state: "attached" });
  await model.selectOption({ label: "qa-model · QA DeepSeek" });
  await model.selectOption(JSON.stringify(["", null]));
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
  const chosenFolder = join(dataDir, "qa-selected-workspace");
  await mkdir(chosenFolder);
  await app.evaluate(({ dialog }, path) => {
    dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [path] });
  }, chosenFolder);
  await page.locator(".flux-workspace-trigger").click();
  await page.getByRole("button", { name: "打开本地文件夹…" }).click();
  await page.getByRole("button", { name: "当前项目：qa-selected-workspace" }).waitFor();
  const dsh = await (await page.request.get(`${origin}/api/v1/dsh/status`)).json();
  assert.equal(dsh.data.enabled, true);
  assert.equal(dsh.data.workspace, chosenFolder);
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
  await page.getByRole("button", { name: "收起资源管理器" }).click();
  assert.equal(await page.locator(".ide-files").isVisible(), false);
  await page.getByRole("button", { name: "资源管理器", exact: true }).click();
  assert.equal(await page.locator(".ide-files").isVisible(), true);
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
  await page.getByRole("button", { name: "搜索页面或命令" }).click();
  await page.getByRole("dialog", { name: "命令面板" }).waitFor();
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 960, height: 760 });
  await visit("solo", "execution-narrow");
  await page.getByRole("button", { name: "工具与上下文", exact: true }).click();
  await page.getByRole("dialog", { name: "工具与上下文" }).waitFor();
  await captureDesktop(app, join(artifacts, "tools-narrow.png"));
  await page.keyboard.press("Escape");
  await page.setViewportSize({ width: 600, height: 820 });
  await visit("overview", "overview-narrow");
  const rail = page.getByRole("navigation", { name: "Solo 功能" });
  const overviewInRail = rail.getByRole("button", { name: "工作概览" });
  await overviewInRail.waitFor();
  assert.equal(await overviewInRail.locator("span").isVisible(), false);
  await overviewInRail.hover();
  assert.equal(await overviewInRail.locator("span").isVisible(), true);
  assert.equal(await rail.getByRole("button", { name: "设置", exact: true }).count(), 0);
  if (process.platform !== "darwin") {
    await page.locator("flux-window-bar").getByRole("navigation", { name: "工作模式" }).waitFor();
    assert.equal(await page.locator(".flx-topbar").count(), 0);
  }
  await page.getByRole("button", { name: "账户与设置" }).click();
  await page.keyboard.press("Escape");
  assert.equal(await page.getByRole("button", { name: "账户与设置" }).evaluate((button) => button === document.activeElement), true);
  await page.getByRole("button", { name: "账户与设置" }).click();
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
  await page.getByRole("button", { name: "添加密钥", exact: true })
    .and(page.locator(":focus")).waitFor();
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
