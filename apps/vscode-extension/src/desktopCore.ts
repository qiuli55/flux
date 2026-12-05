/**
 * 「回到 Flux 桌面端」的纯路径解析逻辑。
 *
 * 刻意不 import `vscode`：这样可以直接用 `node --test` 覆盖查找顺序，
 * 也方便在 Windows / Linux 两种路径语义下做单测。
 */

import * as path from "path";

export interface DesktopLookup {
  platform: NodeJS.Platform;
  /** IDE 安装目录（例如 <ide>/flux-ide）；桌面端在它的上一级。 */
  ideDir?: string;
  /** FLUX_DESKTOP_PATH 环境变量覆盖。 */
  override?: string;
  /** PATH 环境变量。 */
  pathEnv?: string;
  /** 判断路径是否为可执行文件；注入便于单测。 */
  exists: (candidate: string) => boolean;
}

export function desktopExecutableName(platform: NodeJS.Platform): string {
  return platform === "win32" ? "Flux.Desktop.exe" : "Flux.Desktop";
}

function pathModule(platform: NodeJS.Platform): typeof path.posix | typeof path.win32 {
  return platform === "win32" ? path.win32 : path.posix;
}

/**
 * 从扩展安装路径推出 IDE 安装目录。
 * 打包后的扩展位于 `<ide>/extensions/flux.flux-vscode-<ver>`，上两级就是 `<ide>`。
 */
export function ideDirFromExtensionPath(extensionPath: string, platform: NodeJS.Platform): string {
  const pathmod = pathModule(platform);
  return pathmod.dirname(pathmod.dirname(extensionPath));
}

/** 按优先级列出桌面端候选路径：显式覆盖 → IDE 上一级 → PATH。 */
export function desktopCandidates(options: DesktopLookup): string[] {
  const pathmod = pathModule(options.platform);
  const exe = desktopExecutableName(options.platform);
  const candidates: string[] = [];

  if (options.override && options.override.trim()) {
    candidates.push(options.override.trim());
  }

  if (options.ideDir && options.ideDir.trim()) {
    candidates.push(pathmod.join(pathmod.dirname(options.ideDir), exe));
  }

  for (const dir of (options.pathEnv ?? "").split(pathmod.delimiter)) {
    const trimmed = dir.trim();
    if (!trimmed) {
      continue;
    }
    // PATH 里只接受绝对路径；相对条目（如 "." 或 "bin"）可能被当前工作目录劫持。
    if (!pathmod.isAbsolute(trimmed)) {
      continue;
    }
    candidates.push(pathmod.join(trimmed, exe));
  }

  // Windows 路径大小写不敏感，去重时统一小写比较
  const seen = new Set<string>();
  return candidates.filter((candidate) => {
    const key = options.platform === "win32" ? candidate.toLowerCase() : candidate;
    if (seen.has(key)) {
      return false;
    }
    seen.add(key);
    return true;
  });
}

export function findDesktopExecutable(options: DesktopLookup): string | null {
  return desktopCandidates(options).find(options.exists) ?? null;
}
