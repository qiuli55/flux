# Flux

**集合 agent 的 AI 软件工程操作系统**：统一上下文、统一工具（agent 面：MCP 优先 + CLI 兜底）、统一 Skill，各只有一份真源，所有 agent 共享。

Flux **本身不做 agent**——没有 loop、不组装 prompt、不替 agent 调模型、不存 agent 对话。它内置一个以 **DeepSeek 为基底**的 agent（DSH + Cordis），与 Codex / Claude Code / OpenCode 等外部 agent 经**同一个 agent 面（MCP 优先 + CLI 兜底）**对等消费能力。核心差异化是 **Virtual Workspace**——AI 的每一次改动都以「提案 → 虚拟 diff → 人工审查 → 应用」的流程落地，**永不直接覆盖你的文件**。

代码中的一等运行时是 `dsh` / `codex` / `opencode` / `claude-code`（见 `backend/flux/core/agent_runtime/runtimes/`）。Claude Code 经 `claude -p` 的 stream-json 双向流接入：正文增量来自 `content_block_delta`，原生工具授权经 `--permission-prompt-tool stdio` 回到 Flux 裁决，Flux 能力仍走同一个 MCP 面与一次性令牌，不为它开专用通道。

纸间版的折纸 F 标志与 Android 图标在 [Flux 品牌资源](docs/brand/) 下载。
---

## 快速开始

### 1. 统一 Electron 桌面端（推荐）

桌面端已全面转向 **Electron + React 统一工作台**（`apps/desktop` + `apps/web-dashboard`），自动托管本地 Python 后端服务。需要 Node.js 22+ 与 Python 3.12+：

```powershell
# Windows（缓存与开发数据隔离在仓库 .cache 目录）
.\scripts\desktop-dev.ps1 -Task install
.\scripts\desktop-dev.ps1 -Task start
```

```bash
# Linux / macOS
npm --prefix apps/desktop ci
npm --prefix apps/web-dashboard ci
npm --prefix apps/web-dashboard run build
npm --prefix apps/desktop start
```

完整开发参数、离线调试（`FLUX_CLOUD_LOGIN_REQUIRED=0`）、同窗/独立 Code - OSS 组装及三端打包说明见 [`apps/desktop/README.md`](apps/desktop/README.md)。

### 2. 独立后端开发与自检

```bash
# 1. 建虚拟环境并装依赖（Python >=3.10，推荐 3.12）
make setup

# 2. 复制环境变量模板（密钥留空即可，未配置的供应商保持"未配置"状态）
cp .env.example .env

# 3. 初始化数据库（本地默认使用 SQLite；也可用 make up 切到 PostgreSQL）
make migrate

# 4. 后端全量自检：ruff + format + OpenAPI 契约 + 迁移往返 + pytest
make verify

# 5. 启动后端，浏览器打开 http://127.0.0.1:8000/docs
make run
```

冒烟检查：

```bash
curl -s http://127.0.0.1:8000/api/v1/health/ready
```

## Flux 助理

手机端在助理对话右上角打开「助理设置」。在「助理对话」选择模型来源，在「任务委派」选择执行 Agent 和模型。留空时由助理从可用路线中选择。已创建的任务在独立会话等待启动。助理可以按对话标题或 ID 查找工作节点上的历史。

助理的 Claude 模型使用密钥库中的 Anthropic Console API 密钥。ChatGPT 订阅通过独立的 Sign in with ChatGPT 授权，为 Flux 对话启用 Responses API。首次授权在能打开浏览器的 Linux 或 WSL 环境中运行：

```bash
cd backend
python -m pip install 'PyJWT[crypto]'
PYTHONPATH=. python -m flux.core.model_gateway.chatgpt_sign_in primary --model YOUR_PLAN_MODEL
```

把 `YOUR_PLAN_MODEL` 换成账号可用的模型标识，可以重复传 `--model`。对于自行托管的工作节点，可在节点上先用 `--init-host` 建好主机 ID，并按 [OpenAI 自托管 VM 授权指南](https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms) 将授权文件通过 SSH 安全传到节点的 `FLUX_DSH_HOME/assistant/chatgpt/`。授权文件权限为 `0600`，每个文件对应一个账号来源。只由接收节点续期同一授权文件。

工作节点配置了访问令牌时，手机可用该节点的访问令牌连接。如果使用 Flux 账号云登录访问该节点的助理，节点管理员设置 `FLUX_ASSISTANT_CLOUD_OWNER_ID` 为实际使用者的 Flux 用户 ID。

## 外部 ACP Agent

Flux 可以连接工作节点上已安装的 Cursor CLI、Google Antigravity、Kiro CLI、GitHub Copilot CLI 和 Gemini CLI。用对应官方 CLI 完成授权后，从同一系统用户下运行 `flux agents connect <名称>`。例如 `flux agents connect cursor`。连接成功会登记对应的 Agent 档案，手机重新加载工作节点后即可选择。

| Flux 标识 | 工作节点可执行文件 |
| --- | --- |
| `cursor` | `cursor-agent` |
| `antigravity` | `agy` |
| `kiro` | `kiro-cli` |
| `copilot` | `copilot` |
| `gemini` | `gemini` |

可以通过 `FLUX_<名称大写>_CLI_BINARY` 指定可执行文件路径。该批接入使用 ACP 原生只读模式，支持流式正文和工具状态。CLI 声明支持加载时按会话 ID 续聊。默认模型与账号由各家原生 CLI 管理。需要写文件或运行命令的任务可选择支持相应权限模式的执行 Agent。

### 3. 纯前端展示页

```bash
make demo     # http://127.0.0.1:5188（自带 mock 数据，无需后端）
```

---

## 三条固定口径

1. **任务下发与能力供给分离**：Flux 下发任务；agent 自己带 loop；工具通过连 Flux MCP「借」来。
2. **能力出口唯一**：只开一个 MCP Server（Streamable HTTP，单入口 `POST /mcp`），服务内置 agent、桌面端与外部 agent。
3. **共享上下文只有一份，在 Flux 侧**：agent 的对话历史私有、可丢，切换 agent 不搬迁对话。

配套机制：

- **工具面**：完整清单以 `backend/flux/core/mcp/tools/__init__.py` 的 `TOOLS` 表为唯一权威真源（含 `context.boot`、`workspace.*`、`proposal.preview`、`design.*`、`memory.remember` 等）。
- **权限模式**：`plan` / `normal`（默认，fail-closed）/ `full` / `unattended`，两层闸门（模式白名单 + 令牌能力位）；落盘、commit、push、读密钥不向 Agent 开放工具。
- **变更落地**：提案状态机 + 人工批准后落盘 + 备份/回滚 + 测试门禁；Git 提交仅由用户在 UI 侧触发。
- **上下文压缩**：step 事件日志 → S1–S5 压缩流水线 → 事实脊柱与验证账本，见 [CONTEXT_DESIGN.md](docs/CONTEXT_DESIGN.md)。

---

## 客户端与模块

| 应用 | 技术栈 | 当前状态 |
| --- | --- | --- |
| `apps/desktop` | Electron + TypeScript | **主力跨平台桌面端**：托管本地 Python 服务、一体化窗口顶栏、原生目录选择、账号云登录、同窗/独立 Code - OSS 桥接与三端打包 |
| `apps/web-dashboard` | React 19 + Vite + Monaco + xterm | **统一工作台界面**：桌面端与 Web 共用渲染层，包含 Solo 任务对话、IDE 编辑器与变更审核、真实 OS PTY 集成终端、源代码管理面板、能力资源与设置 |
| `apps/vscode-extension` | TypeScript | VS Code / VSCodium 扩展：提案 Diff 审核、任务对话联动，可打包进同窗/独立 Flux IDE |
| `apps/mobile-controller` | Android（Kotlin） | 手机远程控制端 |
| `apps/showcase-web` | React | 展示页（`make demo`） |
| `apps/desktop-avalonia` | Avalonia + .NET 8 | **已逐步淘汰（历史保留）**：不再作为主力桌面端演进，新功能统一落在 Electron 版本 |

---

## 当前桌面端体验与演进状态

- **统一 Electron 桌面工作台**：
  - **顶栏与导航**：左中右分区布局（左上角全局「导航」菜单直达概览/看板/助理/能力/成本/诊断/设置、`Solo / IDE` 模式切换、工作区与项目选择器；中间命令面板 `Ctrl/Cmd+K`；右侧三栏面板布局开关与「外部工具」收纳菜单）。
  - **Solo 任务中心**：单任务对话、双层宽敞输入区、Agent 选择与决策策略、运行中取消执行、变更审核一键跳转 IDE（多 Agent 流水线编排暂未开放，后续按需演进）。
  - **IDE 工作台**：Monaco 编辑器、文件树（新建/重命名/删除/折叠）、全局搜索与替换、左侧一体化源代码管理面板（状态查看/暂存/提交）、变更提案行内批准落盘与回滚、真实 OS PTY 底部终端，以及顶栏「外部工具」一键切换同窗 Code - OSS 或独立 Flux IDE 窗口。
  - **启动与登录**：并行加载前端与本地服务迁移，支持既有账号云密码登录与系统浏览器授权回跳。
- **后续规划**：完整桌面端 Git / GitHub 工作流（分支切换/新建、Diff 视图、远程拉取/推送、历史与 PR 联动）将在后续阶段接入。

---

## 文档地图

| 文档 | 内容 |
| --- | --- |
| [apps/desktop/README.md](apps/desktop/README.md) | Electron 桌面端开发、测试、同窗/独立 IDE 与三端打包指南 |
| [docs/FLUX_TARGET_ARCHITECTURE.md](docs/FLUX_TARGET_ARCHITECTURE.md) | 目标架构与演进方向 |
| [docs/Flux_Master_Spec_v0.1.md](docs/Flux_Master_Spec_v0.1.md) | 核心规格文档 |
| [docs/CONTEXT_DESIGN.md](docs/CONTEXT_DESIGN.md) | 上下文机制设计（step / 压缩 / 脱敏 / 验证） |
| [docs/openapi.json](docs/openapi.json) | 后端 OpenAPI 契约（随代码提交） |
| [docs/interface-coverage.md](docs/interface-coverage.md) | 桌面端界面交互验收记录 |

---

## 工程约定

- `backend/flux/api/` 只做协议转换，业务逻辑位于 `backend/flux/core/`；外部调用必须走 Connector；密钥仅由 Provider 内部读取，绝不下发 Agent、绝不写入仓库。
- 提交信息使用 `feat:` / `fix:` / `docs:` / `chore:` 前缀。
- 前端与桌面端常用校验命令：
  ```bash
  npm --prefix apps/web-dashboard test
  npm --prefix apps/web-dashboard run build
  npm --prefix apps/desktop test
  ```
