# Flux

[MIT 许可证](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md) · [参与贡献](CONTRIBUTING.md)

Flux 集成多种 AI Agent，在桌面与手机端管理对话、任务、上下文和审核。内置 DSH 通过官方 SDK 执行。外部 Agent 的 SDK 候选按节点启用，当前支持范围见 [官方 SDK 接入](docs/AGENT_SDK.md)。

工作区变更通过提案、Diff、审核和应用流程落地。项目可设置验证命令，失败记录和回滚证据会进入原任务。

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

## 外部 Agent

查看 [官方 SDK 接入](docs/AGENT_SDK.md) 的支持矩阵、OpenCode Go 和密钥库模型配置。旧版 CLI 与 ACP 接入已标为废弃，用于既有节点过渡。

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
- **上下文压缩与结构化记忆**：step 事件日志 → S1–S5 压缩流水线 → 事实脊柱与验证账本，见 [CONTEXT_DESIGN.md](docs/CONTEXT_DESIGN.md)；支持结构化项目记忆笔记（`project_memory_notes`）、主题化 Wiki 索引（`memory.wiki`）与 4 阶段离线 Grounded Dreaming（`memory.dream`）。
- **创作三分区与生成式组件**：严格划分三大创作区并禁止串区——① **交互页面**（`artifact.publish(type=page)`，承载 3D / WebGL / Three.js / Canvas / 动画 / 交互式网页与生成式组件，支持沙箱运行与 `file_path` 磁盘直发）、② **设计稿 / 画布**（`design.*` + `design.share`，仅承载静态视觉稿与画板）、③ **文档**（`artifact.publish(type=doc)`，结构化 Markdown 报告与方案）；配套 `flux creation zones|route|list|publish` CLI；Web / Electron 桌面端与 Android 端均内置 KPI 指标卡、对比柱状图、可排序数据表、交互式计划清单与规格确认卡等生成式组件。
- **模型与密钥双格式端点**：密钥库（`api_keys`）同一条凭据支持分别填写 **OpenAI 格式端点**（`base_url`，供 Codex / OpenCode 等常规 Agent 使用）与 **AC（Anthropic Compatible）格式端点**（`anthropic_base_url`，供 Claude Code 及其他仅支持 AC 协议的 Agent 使用）；两个端点不必全填，**至少填写一个**即可，系统按目标 Agent 的协议自动路由。

---

## 客户端与模块

| 应用 | 技术栈 | 当前状态 |
| --- | --- | --- |
| `apps/desktop` | Electron + TypeScript | **主力跨平台桌面端**：托管本地 Python 服务、一体化窗口顶栏、原生目录选择、账号云登录、同窗/独立 Code - OSS 桥接与三端打包 |
| `apps/web-dashboard` | React 19 + Vite + Monaco + xterm | **统一工作台界面**：桌面端与 Web 共用渲染层，包含 Solo 任务对话、IDE 编辑器与变更审核、真实 OS PTY 集成终端、源代码管理面板、能力资源与设置 |
| `apps/vscode-extension` | TypeScript | VS Code / VSCodium 扩展：提案 Diff 审核、任务对话联动，可打包进同窗/独立 Flux IDE |
| `apps/mobile-controller` | Android（Kotlin） | 手机远程控制端 |
| `apps/showcase-web` | React | 展示页（`make demo`） |
| `apps/desktop-avalonia` | Avalonia + .NET 8 | **已下线（2026-12）**：原生桌面端暂停维护与发版，源码与构建脚本仅作归档保留；不再作为主力桌面端演进，桌面体验以 `web-dashboard`、Electron 版与 Flux IDE 为准 |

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

## 开源许可

Flux 的自有代码和随附文档采用 [MIT 许可证](LICENSE)。你可以商用、修改、再分发，也可以把它集成到闭源产品中。分发软件副本或其实质性部分时，请保留版权声明和许可声明。

第三方组件、字体和图标适用各自的授权条款，详见[第三方声明](THIRD_PARTY_NOTICES.md)。源码许可不提供托管服务、模型订阅、API 密钥或调用额度。

Android 可在登录页底部或「我的 → 更多设置 → 开源许可」离线查看许可。

## 工程约定

- `backend/flux/api/` 只做协议转换，业务逻辑位于 `backend/flux/core/`；外部调用必须走 Connector；密钥仅由 Provider 内部读取，绝不下发 Agent、绝不写入仓库。
- 提交信息使用 `feat:` / `fix:` / `docs:` / `chore:` 前缀。
- 前端与桌面端常用校验命令：
  ```bash
  npm --prefix apps/web-dashboard test
  npm --prefix apps/web-dashboard run build
  npm --prefix apps/desktop test
  ```
