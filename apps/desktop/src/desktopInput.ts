/**
 * 桌面输入注入的启动命令选择（纯函数，便于单测）。
 *
 * 正式安装包用 PyInstaller 打好的 ``flux-backend --desktop-input``，不依赖系统 Python；
 * 开发机用仓库 ``.venv`` 的 Python 跑同一个入口 ``desktop_entry.py --desktop-input``。
 */
import { join } from "node:path";

export interface DesktopInputCommand {
  command: string;
  args: string[];
}

export interface DesktopInputCommandInput {
  packaged: boolean;
  resourcesPath: string;
  platform: NodeJS.Platform;
  /** 开发机上的 backend/desktop_entry.py 绝对路径。 */
  desktopEntry: string;
  /** 开发机解析到的 Python 可执行文件（打包时忽略）。 */
  python: string;
}

export function desktopInputCommand(input: DesktopInputCommandInput): DesktopInputCommand {
  if (input.packaged) {
    const executable = input.platform === "win32" ? "flux-backend.exe" : "flux-backend";
    return {
      command: join(input.resourcesPath, "backend", executable),
      args: ["--desktop-input"],
    };
  }
  return { command: input.python, args: [input.desktopEntry, "--desktop-input"] };
}
