import { type CloudAuth, getAuth, refreshAuth, sameAccount } from "./auth";
import { API_BASE } from "./base";

/** 一条任务增量事件（SSE 帧 data / 轮询数组元素同构）。 */
export interface TaskStreamEvent {
  seq: number;
  type: string;
  data: Record<string, unknown>;
}

/** 轮询兜底时的页大小：与后端缓冲上限同量级，一次补完断线期间的事件。 */
const POLL_LIMIT = 200;
/** 轮询间隔：账号云中转只做请求-响应，只能靠它把增量拉回来。 */
const POLL_INTERVAL_MS = 800;

/** Keep each retry tied to the credentials that opened the stream. */
async function connectEvents(url: string, accept: string, signal: AbortSignal): Promise<Response> {
  const auth = getAuth();
  const connect = (token?: string) => fetch(url, {
    headers: { Accept: accept, ...(token ? { Authorization: "Bearer " + token } : {}) }, signal,
  });
  const response = await connect(auth?.accessToken);
  if (response.status !== 401 || !auth || signal.aborted) return response;
  const renewed = await refreshAuth(auth);
  if (!renewed || signal.aborted || getAuth()?.refreshToken !== renewed.refreshToken) return response;
  return connect(renewed.accessToken);
}

async function pollOnce(taskId: string, afterSeq: number, signal: AbortSignal): Promise<TaskStreamEvent[]> {
  const url = `${API_BASE}/tasks/${encodeURIComponent(taskId)}/events?after_seq=${afterSeq}`;
  const response = await connectEvents(url, "application/json", signal);
  if (!response.ok) throw new Error("任务事件轮询不可用");
  const body = (await response.json()) as { data?: unknown };
  const items = Array.isArray(body.data) ? body.data : [];
  return items.filter(
    (item): item is TaskStreamEvent =>
      typeof item === "object" &&
      item !== null &&
      typeof (item as TaskStreamEvent).type === "string" &&
      typeof (item as TaskStreamEvent).seq === "number",
  );
}

/** 用 `/events` 轮询补增量：账号云中转承载不了 SSE 时的兜底通道。 */
async function pollTaskEvents(
  taskId: string,
  signal: AbortSignal,
  afterSeq: number,
  owner: CloudAuth | null,
  onEvent: (type: string, event: TaskStreamEvent) => void,
) {
  let cursor = afterSeq;
  while (!signal.aborted && sameAccount(owner, getAuth())) {
    let events: TaskStreamEvent[] = [];
    try {
      events = await pollOnce(taskId, cursor, signal);
    } catch {
      if (signal.aborted) return;
    }
    if (signal.aborted || !sameAccount(owner, getAuth())) return;
    for (const event of events) {
      if (event.seq <= cursor) continue;
      cursor = event.seq;
      onEvent(event.type, event);
    }
    if (events.length >= POLL_LIMIT) continue;
    await waitFor(signal, POLL_INTERVAL_MS);
  }
}

/** 轮询间隔；abort 时立即返回，且只挂一个一次性监听（不随轮次累积）。 */
function waitFor(signal: AbortSignal, ms: number): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) {
      resolve();
      return;
    }
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      window.clearTimeout(timer);
      resolve();
    }
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

/**
 * Stream task events with the same bearer credentials as the REST client.
 *
 * `onEvent` 同时拿到事件类型与整帧：只关心「要不要刷新」的调用方继续只读第一个参数，
 * 需要渲染增量时间线的调用方直接消费 `event`。
 *
 * SSE 不可用（反向代理缓冲、账号云中转只做请求-响应）时自动退化为 `/events` 轮询，
 * 调用方不需要感知两种通道的差异。
 */
export async function streamTaskEvents(
  taskId: string,
  signal: AbortSignal,
  onEvent: (type: string, event?: TaskStreamEvent) => void,
  afterSeq = 0,
) {
  const url = `${API_BASE}/tasks/${encodeURIComponent(taskId)}/stream?after_seq=${Math.max(0, afterSeq)}`;
  const owner = getAuth();
  const response = await connectEvents(url, "text/event-stream", signal);
  if (!sameAccount(owner, getAuth())) {
    await response.body?.cancel();
    return;
  }
  if (!response.ok || !response.body || !response.headers.get("content-type")?.includes("text/event-stream")) {
    await pollTaskEvents(taskId, signal, afterSeq, owner, onEvent);
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (done) return;
      if (!sameAccount(owner, getAuth())) {
        await reader.cancel();
        return;
      }
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const data = frame.split(/\r?\n/).filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trimStart()).join("\n");
        if (!data) continue;
        let event: TaskStreamEvent;
        try { event = JSON.parse(data) as TaskStreamEvent; } catch { continue; }
        if (typeof event?.type === "string") onEvent(event.type, event);
      }
    }
  } finally {
    reader.releaseLock();
  }
}
