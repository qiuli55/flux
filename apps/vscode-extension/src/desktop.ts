import * as vscode from "vscode";
import { spawn } from "child_process";
import * as fs from "fs";
import * as path from "path";

import { findDesktopExecutable, ideDirFromExtensionPath } from "./desktopCore";

/** 定位 Flux 桌面端可执行文件；找不到返回 null。 */
export function resolveDesktopTarget(): string | null {
  const extension = vscode.extensions.getExtension("flux.flux-vscode");
  const ideDir = extension
    ? ideDirFromExtensionPath(extension.extensionPath, process.platform)
    : undefined;

  return findDesktopExecutable({
    platform: process.platform,
    ideDir,
    override: process.env.FLUX_DESKTOP_PATH,
    pathEnv: process.env.PATH,
    exists: (candidate) => {
      try {
        if (!fs.statSync(candidate).isFile()) {
          return false;
        }
        if (process.platform !== "win32") {
          fs.accessSync(candidate, fs.constants.X_OK);
        }
        return true;
      } catch {
        return false;
      }
    },
  });
}

/** 「回到 Flux 桌面端」：后台拉起桌面客户端，不影响 IDE 自身。 */
export async function openFluxDesktop(): Promise<void> {
  const target = resolveDesktopTarget();
  if (!target) {
    void vscode.window.showInformationMessage(
      "未找到 Flux 桌面端，请从桌面客户端一键打开 IDE"
    );
    return;
  }

  try {
    const child = spawn(target, [], {
      detached: true,
      stdio: "ignore",
      cwd: path.dirname(target),
    });
    child.on("error", (err) => {
      void vscode.window.showErrorMessage(`打开 Flux 桌面端失败：${err.message}`);
    });
    child.unref();
    void vscode.window.setStatusBarMessage("$(check) 已打开 Flux 桌面端", 3000);
  } catch (err) {
    void vscode.window.showErrorMessage(`打开 Flux 桌面端失败：${(err as Error).message}`);
  }
}
