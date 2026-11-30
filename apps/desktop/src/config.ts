import { access, mkdir, readFile, rename, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";
import type { DesktopPreferences } from "./contracts.js";

export function dataDirectory(env = process.env): string {
  return resolve(env.FLUX_DATA_DIR || join(homedir(), ".flux"));
}

export async function loadPreferences(file: string): Promise<DesktopPreferences> {
  try {
    const value: unknown = JSON.parse(await readFile(file, "utf8"));
    if (!value || typeof value !== "object") return {};
    const raw = value as DesktopPreferences;
    const prefs: DesktopPreferences = {};
    if (Number.isInteger(raw.port) && raw.port! >= 1024 && raw.port! <= 65535) prefs.port = raw.port;
    if (typeof raw.workspaceRoot === "string" && raw.workspaceRoot.trim()) prefs.workspaceRoot = raw.workspaceRoot;
    const b = raw.bounds;
    if (b && Number.isFinite(b.width) && Number.isFinite(b.height)) {
      prefs.bounds = {
        width: Math.max(960, Math.min(7680, b.width)),
        height: Math.max(640, Math.min(4320, b.height)),
        ...(Number.isFinite(b.x) ? { x: b.x } : {}),
        ...(Number.isFinite(b.y) ? { y: b.y } : {}),
        maximized: b.maximized === true,
      };
    }
    return prefs;
  } catch { return {}; }
}

export async function savePreferences(file: string, prefs: DesktopPreferences): Promise<void> {
  await mkdir(dirname(file), { recursive: true });
  const temporary = `${file}.tmp`;
  await writeFile(temporary, JSON.stringify(prefs, null, 2), { mode: 0o600 });
  await rename(temporary, file);
}

export async function findPython(repoRoot: string, configured = process.env.FLUX_PYTHON_PATH): Promise<string> {
  if (configured) {
    await access(configured);
    return configured;
  }
  const executable = process.platform === "win32" ? "Scripts/python.exe" : "bin/python";
  const python = join(repoRoot, ".venv", executable);
  try { await access(python); return python; }
  catch { throw new Error("未找到 Python 环境。请创建仓库 .venv，或设置 FLUX_PYTHON_PATH 指向已安装后端依赖的 Python。"); }
}
