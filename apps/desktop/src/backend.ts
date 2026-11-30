import { spawn, type ChildProcess } from "node:child_process";
import { EventEmitter } from "node:events";
import { setTimeout as delay } from "node:timers/promises";
import type { DesktopState } from "./contracts.js";

export interface BackendOptions {
  command: string;
  args: string[];
  cwd: string;
  env: NodeJS.ProcessEnv;
  origin: string;
  dataDir: string;
  timeoutMs?: number;
}

export class BackendHost extends EventEmitter {
  private child: ChildProcess | null = null;
  private stopping = false;
  private starting = false;
  private state: DesktopState;

  constructor(private readonly options: BackendOptions) {
    super();
    this.state = { phase: "stopped", message: "本地服务尚未启动", logs: [], dataDir: options.dataDir };
  }

  snapshot(): DesktopState { return { ...this.state, logs: [...this.state.logs] }; }

  private publish(phase: DesktopState["phase"], message: string): void {
    this.state = { ...this.state, phase, message };
    this.emit("state", this.snapshot());
  }

  private log(chunk: Buffer): void {
    const lines = chunk.toString("utf8").split(/\r?\n/).filter(Boolean).map((line) => line.slice(-2000));
    this.state.logs = [...this.state.logs, ...lines].slice(-60);
  }

  async start(): Promise<void> {
    if (this.starting || this.stopping) throw new Error("本地服务正在切换状态，请稍后重试");
    if (this.child) return;
    this.starting = true;
    this.state.logs = [];
    this.publish("starting", "正在迁移数据库并启动本地服务…");
    try {
      const child = spawn(this.options.command, this.options.args, {
        cwd: this.options.cwd, env: this.options.env,
        stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
        detached: process.platform !== "win32",
      });
      this.child = child;
      child.stdout?.on("data", (chunk: Buffer) => this.log(chunk));
      child.stderr?.on("data", (chunk: Buffer) => this.log(chunk));
      child.once("error", (error) => {
        if (this.child === child) this.child = null;
        this.publish("failed", `无法启动本地服务：${error.message}`);
      });
      child.once("exit", (code, signal) => {
        if (this.child === child) this.child = null;
        if (!this.stopping) this.publish("failed", `本地服务已退出（${signal || code}），可以重试启动。`);
      });
      const deadline = Date.now() + (this.options.timeoutMs ?? 90_000);
      while (Date.now() < deadline) {
        if (this.stopping) throw new Error("启动已取消");
        if (this.state.phase === "failed") throw new Error(this.state.message);
        try {
          const response = await fetch(`${this.options.origin}/api/v1/health`, { signal: AbortSignal.timeout(1500) });
          const body = await response.json() as { success?: boolean; data?: { status?: string } };
          if (response.ok && body.success === true && body.data?.status === "ok") {
            if (this.stopping) throw new Error("启动已取消");
            this.publish("ready", "本地服务已连接");
            return;
          }
        } catch { /* 服务迁移期间尚未监听端口，继续等待。 */ }
        await delay(250);
      }
      throw new Error("本地服务启动超时，请查看启动日志后重试。");
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      await this.terminate();
      this.publish("failed", message);
      throw error;
    } finally { this.starting = false; }
  }

  private async terminate(): Promise<void> {
    const child = this.child;
    if (!child) return;
    this.stopping = true;
    try {
      const exited = new Promise<void>((resolve) => child.once("exit", () => resolve()));
      // Python 入口监听 stdin，先请求优雅关闭，允许数据库与 Agent 完成清理。
      child.stdin?.on("error", () => undefined);
      child.stdin?.end("shutdown\n");
      await Promise.race([exited, delay(3000)]);
      if (child.exitCode !== null || child.signalCode !== null) return;
      // 超时后清理进程树，避免遗留后端及其子进程。
      if (process.platform === "win32" && child.pid) {
        await new Promise<void>((resolve) => {
          const killer = spawn("taskkill", ["/pid", String(child.pid), "/t", "/f"], { windowsHide: true });
          killer.once("error", () => { child.kill(); resolve(); });
          killer.once("exit", () => resolve());
        });
      } else if (child.pid) {
        try { process.kill(-child.pid, "SIGTERM"); } catch { child.kill("SIGTERM"); }
      }
      await Promise.race([exited, delay(4000)]);
      if (child.exitCode === null && child.signalCode === null && child.pid && process.platform !== "win32") {
        try { process.kill(-child.pid, "SIGKILL"); } catch { child.kill("SIGKILL"); }
      }
      if (this.child === child) this.child = null;
    } finally { this.stopping = false; }
  }

  async stop(): Promise<void> {
    await this.terminate();
    this.publish("stopped", "本地服务已停止");
  }
}
