import { readFile, realpath } from "node:fs/promises";
import { isAbsolute } from "node:path";

export interface DesktopHandoff {
  requestId: string;
  workspaceRoot: string;
  backendOrigin: string;
  projectId?: string;
  taskId?: string;
  changeId?: string;
}

const ID = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i;

export function parseDesktopHandoff(source: string): DesktopHandoff | undefined {
  try {
    const value = JSON.parse(source) as DesktopHandoff | null;
    if (!value || typeof value.requestId !== "string" || !ID.test(value.requestId)
        || typeof value.workspaceRoot !== "string" || !isAbsolute(value.workspaceRoot)
        || typeof value.backendOrigin !== "string") return undefined;
    const endpoint = new URL(value.backendOrigin);
    if (endpoint.protocol !== "http:" || endpoint.hostname !== "127.0.0.1" || !endpoint.port
        || endpoint.origin !== value.backendOrigin) return undefined;
    for (const id of [value.projectId, value.taskId, value.changeId]) {
      if (id !== undefined && (typeof id !== "string" || !ID.test(id))) return undefined;
    }
    return value;
  } catch {
    return undefined;
  }
}

export async function readDesktopHandoff(file: string): Promise<DesktopHandoff | undefined> {
  if (!isAbsolute(file)) return undefined;
  return parseDesktopHandoff(await readFile(file, "utf8").catch(() => ""));
}

export async function folderMatchesHandoff(folder: string, root: string): Promise<boolean> {
  try {
    const [actual, requested] = await Promise.all([realpath(folder), realpath(root)]);
    return process.platform === "win32" ? actual.toLowerCase() === requested.toLowerCase() : actual === requested;
  } catch {
    return false;
  }
}
