# 外部 Agent 官方 SDK

节点设置 `FLUX_AGENT_SDK_ONLY=1` 启用候选 SDK 运行路径。每个 Agent 通过 Flux 的独立工作进程加载固定版本的官方 SDK。缺少 SDK、渠道协议或权限能力时，本轮停止并返回原因。SDK 负责工具、授权和模型请求，Flux 负责对话、任务、进程回收和可见事件。Flux 内置 DSH 已使用其 SDK，独立于外部 Agent 开关。

| Agent | SDK | 当前候选渠道 |
| --- | --- | --- |
| Codex | `openai-codex==0.174.0` 和配套 `openai-codex-cli-bin==0.174.0` | Flux 库中的 Responses API 通道 |
| Claude Code | `claude-agent-sdk==0.2.190` | Flux 库中的 Anthropic 协议密钥 |
| Cursor | `cursor-sdk==1.5.5` | 节点配置 `CURSOR_API_KEY` 和 `FLUX_CURSOR_SDK_MODEL` |
| GitHub Copilot | `microsoft-copilot-sdk==2.0.8` | Flux 库的兼容模型，或节点配置 `FLUX_COPILOT_GITHUB_TOKEN` |
| Antigravity | `google-antigravity==0.1.24` | Flux 库的 Gemini API |
| OpenCode | `@opencode/sdk@2.4.5` | 节点配置的 OpenCode Go 订阅或 Flux 库的兼容模型 |
| Kiro、独立 Gemini CLI | 尚未接入 | 使用 SDK 模式的节点会拒绝执行 |

这些 SDK 候选仅开放只读计划，当前工作进程禁止编辑、执行命令及加载仓库工具配置。Codex 和 Claude 订阅登录，以及 Cursor 的通用密钥库切换仍需支持。工作节点可以通过 Python 环境的依赖管理安装所需 SDK。打包版 Windows 后端需要独立的 SDK 工作进程，当前以 Python 工作节点为验收入口。

## OpenCode 工作节点

用 Node.js 24 或更新版本在 `backend/flux/core/agent_runtime/sdk_workers/opencode` 执行 `npm ci --ignore-scripts`。使用 Go 订阅时，在工作节点服务环境设置 `FLUX_OPENCODE_GO_API_KEY` 与 `FLUX_OPENCODE_GO_MODEL`，模型用 Go 文档中的原始 ID。密钥库模型由任务显式选择，订阅和密钥库会话分别保存。嵌入 SDK 不读取 OpenCode CLI 登录态。

已用本地模拟上游验证流式正文、进程退出后续聊和工具禁用。真实 Go 订阅仍需在具备相应授权的节点验收。 [OpenCode SDK](https://opencode.ai/docs/build/sdk/) · [OpenCode Go API](https://opencode.ai/docs/console/harnesses#base-urls)

## 已废弃的 CLI 接入

旧 CLI 和 ACP 文档、适配器源码保留用于既有节点过渡。SDK 模式中的任务启动和 Agent 切换使用同一 SDK 就绪检查。旧的桌面 CLI 安装入口在该模式下停用。既有节点需要等目标 Agent 的授权、权限、模型计费及续聊均验证通过再切换。

[Codex Python SDK](https://github.com/openai/codex/blob/main/sdk/python/README.md) · [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview) · [Cursor SDK](https://cursor.com/changelog/sdk-release) · [Copilot SDK BYOK](https://docs.github.com/en/copilot/how-tos/copilot-sdk/auth/byok) · [Antigravity SDK 认证](https://antigravity.google/docs/sdk/authentication/)
