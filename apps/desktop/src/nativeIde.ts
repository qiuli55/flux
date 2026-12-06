import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { constants } from "node:fs";
import { access, mkdir, rename, rm, stat, writeFile } from "node:fs/promises";
import { dirname, isAbsolute, join, resolve } from "node:path";
import type { NativeIdeRequest } from "./contracts.js";

const ID = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i;

export function nativeIdeRequest(value: unknown): NativeIdeRequest {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("无法识别 IDE 请求");
  const input = value as Record<string, unknown>;
  const request: NativeIdeRequest = {};
  for (const key of ["projectId", "taskId", "changeId"] as const) {
    const id = input[key];
    if (id === undefined || id === null) continue;
    if (typeof id !== "string" || !ID.test(id)) throw new Error("项目、任务或变更标识无效");
    request[key] = id;
  }
  return request;
}

interface Options {
  dataDir: string;
  repoRoot: string;
  resourcesDir: string;
  platform?: NodeJS.Platform;
  arch?: string;
  env?: NodeJS.ProcessEnv;
}

export async function resolveNativeIde({
  dataDir, repoRoot, resourcesDir, platform = process.platform, arch = process.arch, env = process.env,
}: Options): Promise<string | null> {
  const configured = env.FLUX_IDE_PATH?.trim();
  const name = platform === "win32" ? "VSCodium.exe" : "codium";
  const candidates = configured
    ? [resolve(configured)]
    : [
        join(resourcesDir, "flux-ide", name),
        join(dataDir, "ide", "flux-ide", name),
        join(dataDir, "ide", name),
        join(repoRoot, "build", `flux-ide-${platform}-${arch}`, "flux-ide", name),
      ];
  for (const candidate of candidates) {
    if (platform === "win32" && !candidate.toLowerCase().endsWith(".exe")) continue;
    try {
      if (!(await stat(candidate)).isFile()) continue;
      await access(candidate, platform === "win32" ? constants.F_OK : constants.X_OK);
      return candidate;
    } catch {
      // Try the next installation location.
    }
  }
  return null;
}

export async function launchNativeIde(
  options: Options,
  workspaceRoot: string,
  backendOrigin: string,
  selection: NativeIdeRequest,
): Promise<void> {
  const executable = await resolveNativeIde(options);
  if (!executable) throw new Error("未找到 Flux IDE。请解压预装 Flux 扩展的 IDE 包到数据目录的 ide 下，或设置 FLUX_IDE_PATH。");
  if (!isAbsolute(workspaceRoot) || !(await stat(workspaceRoot)).isDirectory()) {
    throw new Error("当前工作目录不可用，请在 Flux 中重新选择文件夹。");
  }
  const workbenchDir = join(options.dataDir, "desktop", "native-ide");
  const profile = join(workbenchDir, "profile");
  await mkdir(join(profile, "User"), { recursive: true });
  await writeFile(join(profile, "User", "settings.json"), JSON.stringify({
    "workbench.colorTheme": "Flux Paper",
    "workbench.startupEditor": "none",
    "workbench.secondarySideBar.defaultVisibility": "hidden",
  }, null, 2), { flag: "wx", mode: 0o600 }).catch((error: NodeJS.ErrnoException) => {
    if (error.code !== "EEXIST") throw error;
  });
  const handoff = await writeIdeHandoff(workbenchDir, workspaceRoot, backendOrigin, selection);

  const args = ["--user-data-dir", profile, "--reuse-window"];
  const extensionDir = join(dirname(executable), "extensions");
  if (await stat(extensionDir).then((info) => info.isDirectory(), () => false)) {
    args.push("--extensions-dir", extensionDir);
  }
  args.push(workspaceRoot);
  const env: NodeJS.ProcessEnv = { ...(options.env ?? process.env), FLUX_DESKTOP_IDE_HANDOFF: handoff };
  delete env.ELECTRON_RUN_AS_NODE;
  delete env.FLUX_SERVER_URL;
  delete env.FLUX_AUTH_TOKEN;
  await new Promise<void>((resolveStart, rejectStart) => {
    const child = spawn(executable, args, { cwd: workspaceRoot, env, stdio: "ignore", detached: true });
    child.once("error", (error) => rejectStart(new Error(`启动 Flux IDE 失败：${error.message}`)));
    child.once("spawn", () => {
      child.unref();
      resolveStart();
    });
  });
}

export async function writeIdeHandoff(
  directory: string, workspaceRoot: string, backendOrigin: string, selection: NativeIdeRequest,
): Promise<string> {
  const local = new URL(backendOrigin);
  if (local.protocol !== "http:" || local.hostname !== "127.0.0.1" || local.origin !== backendOrigin || !local.port) {
    throw new Error("Flux IDE 只能连接本机桌面后端");
  }
  const handoff = join(directory, "handoff.json");
  const requestId = randomUUID();
  const temporary = join(directory, `${requestId}.tmp`);
  await mkdir(directory, { recursive: true, mode: 0o700 });
  await writeFile(temporary, JSON.stringify({ requestId, workspaceRoot, backendOrigin, ...selection }), { mode: 0o600 });
  try {
    await rename(temporary, handoff);
  } catch (error) {
    await rm(temporary, { force: true });
    throw error;
  }
  return handoff;
}
