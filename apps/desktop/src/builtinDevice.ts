import { readFile, writeFile } from "node:fs/promises";
import { hostname } from "node:os";

interface CloudSession {
  access_token?: unknown;
  user_id?: unknown;
  username?: unknown;
}

export function parseDeviceCredentials(raw: string): Record<string, string> {
  const values: Record<string, string> = {};
  for (const line of raw.split(/\r?\n/)) {
    const separator = line.indexOf("=");
    if (separator <= 0) continue;
    values[line.slice(0, separator).trim()] = line.slice(separator + 1).trim();
  }
  return values;
}

interface Device {
  device_id?: unknown;
  name?: unknown;
  status?: unknown;
}

async function session(file: string): Promise<{ token: string; userId: string }> {
  const raw = JSON.parse(await readFile(file, "utf8")) as CloudSession;
  const token = typeof raw.access_token === "string" ? raw.access_token : "";
  const userId = typeof raw.user_id === "number" ? String(raw.user_id) : typeof raw.user_id === "string" ? raw.user_id : "";
  if (!token || !userId) throw new Error("登录已过期，请重新登录 Flux");
  return { token, userId };
}

async function request(cloud: string, token: string, path: string, body?: unknown): Promise<unknown> {
  const response = await fetch(`${cloud.replace(/\/$/, "")}${path}`, {
    method: body ? "POST" : "GET",
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(20_000),
  });
  if (response.status === 401 || response.status === 403) throw new Error("登录已过期，请重新登录 Flux");
  if (!response.ok) throw new Error("暂时无法连接 Flux 设备服务");
  return response.json();
}

/** Keep the device credential in the main process. The renderer only receives its public ID. */
export async function builtinDeviceId(options: {
  cloud: string;
  sessionFile: string;
  credentialsFile: string;
  platform: string;
}): Promise<string> {
  const { token, userId } = await session(options.sessionFile);
  const name = `Flux Desktop ${hostname()}`.slice(0, 128);
  try {
    const raw = await readFile(options.credentialsFile, "utf8");
    const values = parseDeviceCredentials(raw);
    if (values.FLUX_DEVICE_ID && values.FLUX_DEVICE_TOKEN && values.FLUX_ACCOUNT_ID === userId) return values.FLUX_DEVICE_ID;
  } catch { /* Register or rebind below. */ }

  const listed = await request(options.cloud, token, "/api/devices");
  const devices = Array.isArray(listed) ? listed as Device[] : [];
  const existing = devices.find((device) => device.name === name && typeof device.device_id === "string");
  const registered = await request(options.cloud, token, "/api/devices", {
    name: existing?.name ?? name,
    platform: options.platform,
    version: "desktop",
  }) as Device & { device_token?: unknown };
  if (typeof registered.device_id !== "string" || !registered.device_id || typeof registered.device_token !== "string" || !registered.device_token) {
    throw new Error("账号云没有返回有效的设备身份");
  }
  const content = `FLUX_DEVICE_ID=${registered.device_id}\nFLUX_DEVICE_TOKEN=${registered.device_token}\nFLUX_ACCOUNT_ID=${userId}\n`;
  await writeFile(options.credentialsFile, content, { encoding: "utf8", mode: 0o600 });
  return registered.device_id;
}
