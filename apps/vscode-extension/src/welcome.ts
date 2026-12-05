/**
 * Flux 欢迎视图（活动栏侧栏 WebviewView）。
 *
 * 用中文展示与 Flux 后端的实时连接状态，并提供打开项目 / 检查连接 /
 * 设置服务器地址 / 回到 Flux 桌面端四个入口。视觉严格沿用 Terminal Noir
 * 令牌：近黑基底、发丝线、单色电光青绿，零阴影 / 零渐变 / 零辉光。
 */

import * as vscode from "vscode";

export interface WelcomeStatus {
  connected: boolean;
  serverUrl: string;
  /** 离线时的错误信息（会以纯文本渲染）。 */
  detail?: string;
}

export class FluxWelcomeView implements vscode.WebviewViewProvider {
  public static readonly viewType = "fluxWelcome";

  private view?: vscode.WebviewView;
  private status: WelcomeStatus = { connected: false, serverUrl: "" };

  constructor(private readonly extensionUri: vscode.Uri) {}

  resolveWebviewView(view: vscode.WebviewView): void {
    this.view = view;
    view.webview.options = {
      enableScripts: true,
      localResourceRoots: [this.extensionUri],
    };
    view.webview.html = this.html(view.webview);
    view.webview.onDidReceiveMessage((message: { type?: string; action?: string }) => {
      if (message?.type !== "action" || typeof message.action !== "string") {
        return;
      }
      void this.handleAction(message.action);
    });
    this.post();
  }

  updateStatus(status: WelcomeStatus): void {
    this.status = status;
    this.post();
  }

  focus(): void {
    void vscode.commands.executeCommand("fluxWelcome.focus");
  }

  private post(): void {
    void this.view?.webview.postMessage({ type: "status", status: this.status });
  }

  private async handleAction(action: string): Promise<void> {
    switch (action) {
      case "openFolder":
        await vscode.commands.executeCommand("workbench.action.files.openFolder");
        break;
      case "healthCheck":
        await vscode.commands.executeCommand("flux.healthCheck");
        break;
      case "setServer":
        await vscode.commands.executeCommand("flux.setServer");
        break;
      case "openDesktop":
        await vscode.commands.executeCommand("flux.openDesktop");
        break;
      default:
        break;
    }
  }

  private html(webview: vscode.Webview): string {
    const nonce = makeNonce();
    const csp = [
      "default-src 'none'",
      `style-src ${webview.cspSource} 'unsafe-inline'`,
      `script-src 'nonce-${nonce}'`,
    ].join("; ");

    return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta http-equiv="Content-Security-Policy" content="${csp}" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Flux IDE</title>
<style>
  :root {
    --tn-bg: #090b0d;
    --tn-panel: #0b0e11;
    --tn-hover: #101418;
    --tn-panel-3: #161a1e;
    --tn-line: #1b2024;
    --tn-line-soft: #14181c;
    --tn-line-strong: #2b3238;
    --tn-text: #e7ecea;
    --tn-text-2: #9ca6a4;
    --tn-text-3: #6c7674;
    --tn-text-4: #49514f;
    --tn-accent: #3df5a8;
    --tn-accent-2: #22c98a;
    --tn-accent-ink: #04231f;
    --tn-danger: #ff7a6e;
    --tn-warn: #e8b25e;
    --tn-ui: "Microsoft YaHei UI", "Segoe UI", "Microsoft YaHei", sans-serif;
    --tn-mono: "Cascadia Mono", Consolas, "Courier New", monospace;
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    background: var(--tn-bg);
    color: var(--tn-text);
    font-family: var(--tn-ui);
    font-size: 13px;
    line-height: 1.65;
  }
  body { padding: 14px 14px 20px; }
  .brand { display: flex; align-items: center; gap: 9px; margin-bottom: 4px; }
  .brand svg { width: 26px; height: 26px; flex: none; }
  .brand-name { font-size: 15px; font-weight: 600; letter-spacing: 0.2px; }
  .brand-sub { font-size: 11px; color: var(--tn-text-4); letter-spacing: 1.6px; }
  .intro { color: var(--tn-text-3); font-size: 12px; margin: 8px 0 14px; }
  .card {
    background: var(--tn-panel);
    border: 1px solid var(--tn-line);
    border-radius: 6px;
    padding: 12px;
    margin-bottom: 12px;
  }
  .card-title {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin-bottom: 8px;
    font-size: 11px;
    color: var(--tn-text-4);
    letter-spacing: 1.4px;
  }
  .status-pill {
    font-size: 11px;
    letter-spacing: 0;
    padding: 1px 8px;
    border-radius: 999px;
    border: 1px solid var(--tn-line-strong);
    color: var(--tn-text-2);
    background: var(--tn-panel-3);
  }
  .status-pill.ok { color: var(--tn-accent); border-color: var(--tn-accent); }
  .status-pill.off { color: var(--tn-danger); border-color: var(--tn-danger); }
  .status-row { display: flex; align-items: center; gap: 8px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--tn-text-4); flex: none; }
  .dot.ok { background: var(--tn-accent); }
  .dot.off { background: var(--tn-danger); }
  .server {
    font-family: var(--tn-mono);
    font-size: 12px;
    color: var(--tn-text-2);
    word-break: break-all;
  }
  .detail { margin-top: 6px; font-size: 12px; color: var(--tn-text-4); word-break: break-word; }
  .actions { display: flex; flex-direction: column; gap: 8px; }
  .action {
    display: flex;
    align-items: center;
    gap: 10px;
    width: 100%;
    text-align: left;
    padding: 9px 11px;
    border-radius: 5px;
    border: 1px solid var(--tn-line);
    background: var(--tn-panel);
    color: var(--tn-text);
    font-family: var(--tn-ui);
    font-size: 13px;
    cursor: pointer;
  }
  .action:hover { background: var(--tn-hover); border-color: var(--tn-line-strong); }
  .action:focus-visible { outline: 1px solid var(--tn-accent); outline-offset: 1px; }
  .action .mark { width: 18px; color: var(--tn-text-3); text-align: center; flex: none; }
  .action:hover .mark { color: var(--tn-accent); }
  .action .label { display: flex; flex-direction: column; }
  .action .label small { color: var(--tn-text-4); font-size: 11px; }
  .action.primary {
    background: var(--tn-accent);
    border-color: var(--tn-accent);
    color: var(--tn-accent-ink);
    font-weight: 600;
  }
  .action.primary:hover { background: var(--tn-accent-2); border-color: var(--tn-accent-2); }
  .action.primary .mark, .action.primary .label small { color: var(--tn-accent-ink); }
  .hint {
    margin-top: 14px;
    padding-top: 10px;
    border-top: 1px solid var(--tn-line-soft);
    color: var(--tn-text-4);
    font-size: 11px;
  }
  kbd {
    font-family: var(--tn-mono);
    font-size: 11px;
    color: var(--tn-text-3);
    border: 1px solid var(--tn-line);
    border-radius: 3px;
    padding: 0 4px;
  }
</style>
</head>
<body>
  <div class="brand">
    <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <path d="M12 2.6 20.5 6v12L12 21.4 3.5 18V6L12 2.6Z" stroke="#c9d3d0" stroke-width="1.6" stroke-linejoin="round"/>
      <path d="M13.5 7.4 8.5 13.1h3.2l-1.2 4.3 5-5.9h-3.2l1.2-4.1Z" fill="#3df5a8"/>
    </svg>
    <div>
      <div class="brand-name">Flux IDE</div>
      <div class="brand-sub">TERMINAL NOIR</div>
    </div>
  </div>
  <p class="intro">项目、任务与 Agent 协作，都在这一个窗口里。</p>

  <div class="card">
    <div class="card-title">
      <span>后端连接</span>
      <span id="pill" class="status-pill">检测中</span>
    </div>
    <div class="status-row">
      <span id="dot" class="dot"></span>
      <span id="server" class="server">—</span>
    </div>
    <div id="detail" class="detail">正在读取 Flux 后端地址…</div>
  </div>

  <div class="actions">
    <button class="action primary" data-action="openFolder">
      <span class="mark">▸</span>
      <span class="label">打开文件夹 / 项目<small>选择要编辑的代码目录</small></span>
    </button>
    <button class="action" data-action="healthCheck">
      <span class="mark">⟳</span>
      <span class="label">检查连接<small>重新探测 Flux 后端</small></span>
    </button>
    <button class="action" data-action="setServer">
      <span class="mark">⚙</span>
      <span class="label">设置服务器地址<small>自定义 Flux 后端地址</small></span>
    </button>
    <button class="action" data-action="openDesktop">
      <span class="mark">⌂</span>
      <span class="label">回到 Flux 桌面端<small>切回原生桌面客户端</small></span>
    </button>
  </div>

  <div class="hint">按 <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>F</kbd> 打开 Flux 快捷菜单</div>

<script nonce="${nonce}">
  const vscode = acquireVsCodeApi();
  const pill = document.getElementById("pill");
  const dot = document.getElementById("dot");
  const server = document.getElementById("server");
  const detail = document.getElementById("detail");

  document.querySelectorAll("[data-action]").forEach(function (button) {
    button.addEventListener("click", function () {
      vscode.postMessage({ type: "action", action: button.getAttribute("data-action") });
    });
  });

  function apply(status) {
    if (!status) {
      return;
    }
    const ok = !!status.connected;
    pill.textContent = ok ? "已连接" : "未连接";
    pill.className = "status-pill " + (ok ? "ok" : "off");
    dot.className = "dot " + (ok ? "ok" : "off");
    server.textContent = status.serverUrl || "—";
    detail.textContent = ok ? "Flux 后端可用，可以创建任务或审查提案。" : (status.detail || "请检查服务器地址或稍后重试。");
  }

  window.addEventListener("message", function (event) {
    const message = event.data;
    if (message && message.type === "status") {
      apply(message.status);
    }
  });
</script>
</body>
</html>`;
  }
}

function makeNonce(): string {
  const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
  let text = "";
  for (let i = 0; i < 32; i += 1) {
    text += chars.charAt(Math.floor(Math.random() * chars.length));
  }
  return text;
}
