/**
 * 桌面宿主客户端：向本机后端登记心跳、轮询待执行命令、回传结果（R8）。
 *
 * 只有带 `X-Flux-Desktop: 1` 的桌面进程能登记 / 取命令；Web 工作台没有这条通道。
 * 命令执行结果无论成功失败都显式回传，后端不会把未执行的操作当成成功。
 */
import { randomUUID } from "node:crypto";

export interface DesktopCommand {
  id: string;
  kind: string;
  session_key: string;
  payload: Record<string, unknown>;
}

export type CommandHandler = (command: DesktopCommand) => Promise<Record<string, unknown>>;

export interface HostOptions {
  origin: string;
  handler: CommandHandler;
  fetchImpl?: typeof fetch;
  heartbeatMs?: number;
  pollWaitSeconds?: number;
  onError?: (error: unknown) => void;
}

const HEADERS = { "Content-Type": "application/json", "X-Flux-Desktop": "1" };

export class DesktopHostClient {
  readonly hostId = randomUUID();
  private readonly fetchImpl: typeof fetch;
  private stopped = true;
  private heartbeatTimer: NodeJS.Timeout | null = null;
  private pollTimer: NodeJS.Timeout | null = null;
  private polling = false;

  constructor(private readonly options: HostOptions) {
    this.fetchImpl = options.fetchImpl ?? fetch;
  }

  start(): void {
    if (!this.stopped) return;
    this.stopped = false;
    void this.heartbeat();
    this.heartbeatTimer = setInterval(
      () => void this.heartbeat(),
      Math.max(1000, this.options.heartbeatMs ?? 5000),
    );
    this.pollTimer = setInterval(() => void this.pollOnce(), 250);
  }

  async stop(): Promise<void> {
    this.stopped = true;
    if (this.heartbeatTimer) clearInterval(this.heartbeatTimer);
    if (this.pollTimer) clearInterval(this.pollTimer);
    this.heartbeatTimer = null;
    this.pollTimer = null;
    try {
      await this.fetchImpl(`${this.options.origin}/api/v1/desktop/host/unregister`, {
        method: "POST",
        headers: HEADERS,
        body: JSON.stringify({ host_id: this.hostId }),
        signal: AbortSignal.timeout(2000),
      });
    } catch {
      // 退出时后端可能已经停止，注销失败不影响退出。
    }
  }

  private async heartbeat(): Promise<void> {
    if (this.stopped) return;
    try {
      await this.fetchImpl(`${this.options.origin}/api/v1/desktop/host/heartbeat`, {
        method: "POST",
        headers: HEADERS,
        body: JSON.stringify({ host_id: this.hostId, capabilities: ["browser", "desktop"] }),
        signal: AbortSignal.timeout(4000),
      });
    } catch (error) {
      this.options.onError?.(error);
    }
  }

  /** 短轮询 + 后端长轮询：一次只取一条命令，避免并发执行抢占用户桌面。 */
  private async pollOnce(): Promise<void> {
    if (this.stopped || this.polling) return;
    this.polling = true;
    try {
      const wait = Math.max(0, Math.min(30, this.options.pollWaitSeconds ?? 10));
      const response = await this.fetchImpl(
        `${this.options.origin}/api/v1/desktop/commands/next?wait=${wait}`,
        { headers: { "X-Flux-Desktop": "1" }, signal: AbortSignal.timeout((wait + 10) * 1000) },
      );
      if (response.status === 204 || !response.ok) return;
      const payload = (await response.json()) as {
        success?: boolean;
        data?: DesktopCommand;
      };
      const command = payload.data;
      if (!payload.success || !command?.id) return;
      let result: Record<string, unknown>;
      try {
        result = await this.options.handler(command);
        await this.complete(command.id, true, result);
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        await this.complete(command.id, false, undefined, message);
      }
    } catch (error) {
      this.options.onError?.(error);
    } finally {
      this.polling = false;
    }
  }

  private async complete(
    id: string,
    ok: boolean,
    data?: Record<string, unknown>,
    error = "",
  ): Promise<void> {
    try {
      await this.fetchImpl(`${this.options.origin}/api/v1/desktop/commands/${id}/result`, {
        method: "POST",
        headers: HEADERS,
        body: JSON.stringify({ ok, data: data ?? null, error }),
        signal: AbortSignal.timeout(5000),
      });
    } catch (failure) {
      this.options.onError?.(failure);
    }
  }
}
