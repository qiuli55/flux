import { strict as assert } from "node:assert";
import { execFileSync } from "node:child_process";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { _electron } from "playwright-core";
import electronPath from "electron";

const repoRoot = fileURLToPath(new URL("../../..", import.meta.url));
const appDir = join(repoRoot, "apps", "desktop");
const packagedBinary = process.env.FLUX_SMOKE_EXECUTABLE;
const python = process.env.FLUX_PYTHON_PATH;
assert.ok(python, "Set FLUX_PYTHON_PATH to a Python with the backend dependencies installed.");
const scratch = await mkdtemp(join(tmpdir(), "flux-proposal-review-"));
const dataDir = join(scratch, "data");
const workspace = join(scratch, "project");
const target = join(workspace, "sample.txt");
const monitor = join(scratch, "status-monitor");
const git = (...args) => execFileSync("git", args, { cwd: workspace, encoding: "utf8" }).trim();

let electron;
try {
  await mkdir(workspace);
  await mkdir(dataDir);
  await writeFile(target, "before\n");
  git("init", "-q");
  git("add", "sample.txt");
  git("-c", "user.name=Flux Smoke", "-c", "user.email=smoke@example.invalid", "commit", "-qm", "fixture");
  const head = git("rev-parse", "HEAD");
  await writeFile(monitor, "#!/bin/sh\nsleep 2\n", { mode: 0o700 });

  electron = await _electron.launch({
    executablePath: packagedBinary || electronPath,
    args: packagedBinary ? [] : [appDir],
    env: {
      ...process.env,
      FLUX_BILLING_CLOUD_SYNC: "0",
      FLUX_CLOUD_LOGIN_REQUIRED: "0",
      FLUX_CONTEXT_CLOUD_SYNC: "0",
      FLUX_DATA_DIR: dataDir,
      FLUX_GIT_TIMEOUT_SECONDS: "0.3",
      FLUX_MEMORY_CLOUD_SYNC: "0",
      FLUX_WORKSPACE_ROOT: workspace,
      FLUX_TEST_COMMAND: `"${python}" -c "print('PASS candidate_smoke')"`,
    },
    timeout: 60_000,
  });
  const page = await electron.firstWindow();
  const pageErrors = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await page.waitForURL(/\/solo$/, { timeout: 120_000 });
  await page.locator(".fx-root").waitFor({ timeout: 120_000 });
  const origin = new URL(page.url()).origin;
  const request = async (route, data) => {
    const endpoint = `${origin}/api/v1${route}`;
    const response = data ? await page.request.post(endpoint, { data }) : await page.request.get(endpoint);
    assert.ok(response.ok(), await response.text());
    return (await response.json()).data;
  };
  const project = await request("/projects", { name: "Candidate smoke repo", repository: workspace });
  const task = await request("/tasks", { description: "候选线变更审核", project_id: project.id, start: false });

  // Seed one proposal using the same service the local agent uses.
  const changeId = execFileSync(python, ["-c", `
import asyncio, sys
from flux.config import Settings
from flux.container import Container

async def seed():
    root, db, task_id, project_id = sys.argv[1:]
    container = Container(Settings(
        workspace_root=root, database_url="sqlite+aiosqlite:///" + db,
        cloud_login_required=False, memory_cloud_sync=False,
        billing_cloud_sync=False, context_cloud_sync=False,
    ))
    try:
        proposal = await container.workspace.propose(
            file_path="sample.txt", original_content="before\\n", proposed_content="after\\n",
            task_id=task_id, project_id=project_id,
        )
        print(proposal.id)
    finally:
        await container.dispose()

asyncio.run(seed())
`, workspace, join(dataDir, "flux.db"), task.id, project.id], {
    cwd: scratch,
    env: { ...process.env, FLUX_DATA_DIR: dataDir, PYTHONPATH: join(repoRoot, "backend") },
    encoding: "utf8",
  }).trim().split("\n").at(-1);

  await page.goto(`${origin}/solo?task=${task.id}`);
  await page.getByRole("button", { name: "在 IDE 审核 sample.txt" }).click({ timeout: 30_000 });
  await page.waitForURL(/\/ide$/, { timeout: 15_000 });
  await page.getByRole("button", { name: "审核并落盘" }).click();
  const dialog = page.getByRole("dialog", { name: "变更提案审核" });
  await dialog.waitFor();
  git("config", "core.fsmonitor", monitor);
  const gitTimeout = page.waitForResponse(
    (response) => response.url().endsWith("/api/v1/git/status") && response.status() === 500,
  );
  await dialog.getByRole("button", { name: "批准并落盘" }).click();
  const timeout = await (await gitTimeout).json();
  assert.equal(timeout.code, "git_failed");
  assert.match(timeout.message, /git status 超时/);
  const result = await request(`/workspace/changes/${changeId}`);
  assert.equal(result.status, "applied");
  assert.equal(result.verification.status, "passed");
  const verification = page.locator(".ed-body .proposal-verification");
  await verification.getByText("测试通过", { exact: true }).waitFor();
  await verification.getByText("查看验证详情", { exact: true }).click();
  await verification.getByText("PASS candidate_smoke", { exact: true }).waitFor();
  assert.equal(await page.getByRole("button", { name: "审核并落盘" }).count(), 0);
  assert.equal(await readFile(target, "utf8"), "after\n");
  git("config", "--unset", "core.fsmonitor");
  assert.equal(git("rev-parse", "HEAD"), head);
  assert.equal(git("diff", "--cached", "--name-only"), "");
  assert.deepEqual(pageErrors, []);
  console.log(JSON.stringify({ task: task.id, proposal: changeId, gitTimeout: timeout.code, status: result.status, verification: result.verification.status }));
} finally {
  if (electron) await electron.close();
  await rm(scratch, { force: true, recursive: true });
}
