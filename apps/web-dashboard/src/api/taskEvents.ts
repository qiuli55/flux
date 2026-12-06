import { getAccessToken, getAuth, refreshAuth } from "./auth";
import { API_BASE } from "./base";

/** Stream task events with the same bearer credentials as the REST client. */
export async function streamTaskEvents(taskId: string, signal: AbortSignal, onEvent: (type: string) => void) {
  const url = `${API_BASE}/tasks/${encodeURIComponent(taskId)}/stream`;
  const connect = () => {
    const token = getAccessToken();
    return fetch(url, { headers: { Accept: "text/event-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}) }, signal });
  };
  let response = await connect();
  if (response.status === 401 && getAuth() && await refreshAuth()) response = await connect();
  if (!response.ok || !response.body || !response.headers.get("content-type")?.includes("text/event-stream")) {
    throw new Error("任务事件流不可用");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (!signal.aborted) {
      const { done, value } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const data = frame.split(/\r?\n/).filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trimStart()).join("\n");
        if (!data) continue;
        let event: { type?: string };
        try { event = JSON.parse(data); } catch { continue; }
        if (typeof event?.type === "string") onEvent(event.type);
      }
    }
  } finally {
    reader.releaseLock();
  }
}
