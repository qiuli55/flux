<p align="center">
  <img src="docs/brand/flux-paper-mark.svg" alt="Flux" width="76" />
</p>

<h1 align="center">Flux</h1>

<p align="center">
  <strong>多 Agent 统一编排、可控变更落地与跨端协作工作台</strong><br />
  把对话、上下文、工具权限、代码提案审核与三端体验统一在一套工程底座上
</p>

<p align="center">
  <a href="LICENSE">MIT 许可证</a> ·
  <a href="THIRD_PARTY_NOTICES.md">第三方声明</a> ·
  <a href="CONTRIBUTING.md">参与贡献</a> ·
  <a href="docs/AGENT_SDK.md">官方 SDK 接入</a> ·
  <a href="docs/brand/">品牌资源</a>
</p>

---

## Flux 解决什么问题？

用 AI Agent 做真实软件工程和日常创作，很快会撞上五道墙：

| 痛点 | 常见做法的问题 | Flux 的解法 |
| --- | --- | --- |
| **多 Agent 割裂、切模型丢上下文** | 每个 Agent 各自维护历史，换引擎或切模型就得从头解释项目背景 | **共享上下文只在 Flux 侧**：记录 step 事件流、经 S1–S5 压缩生成事实脊柱与验证账本，Agent 自身历史私有可丢，随时切换内置 DSH 与外部官方 SDK Agent 不搬迁对话 |
| **Agent 盲改代码、失控难回滚** | 直接放开写盘和 Shell 权限，改坏文件后无审核、无验证证据、难定位 | **提案状态机 + 人工门禁**：所有工作区修改先生成提案与 Diff，人工批准后带备份落盘；项目级验证命令的失败记录与回滚证据自动回流原任务，Git 提交仅由用户触发 |
| **工具与密钥暴露面过大** | 每个插件各自拿密钥、各自开权限，既难审计又容易泄露 | **单一 MCP 出口 + 双层权限闸门**：仅暴露唯一 Streamable HTTP MCP 入口（`POST /mcp`）；四档权限模式默认 `normal`（fail-closed）；密钥仅由 Provider 内部读取，绝不下发 Agent、绝不入库 |
| **桌面与手机割裂、外出难接管** | 任务只在电脑终端里跑，离开工位就看不到进度、批不了决策、补不了指令 | **跨端统一工作台**：Electron + React 桌面端（Solo 对话 + Monaco IDE + 真实 PTY 终端 + 源码管理 + Code - OSS 桥接）与 Android 纸间端（v0.9.70，中英双语听写、决策审批、多模态上传）无缝协同，并支持向独立常驻助手 **FluxBot** 授权只读跟进链接 |
| **页面、设计稿与文档混为一谈** | 3D/交互页被当成静态图渲染，或静态设计稿被塞进纯文本导致体验崩坏 | **创作三分区硬隔离**：严格区分「交互页面（`page`）」「设计稿画布（`design`）」「文档（`doc`）」并禁止串区，三端统一渲染生成式组件 |

---

## 核心架构与三条固定口径

Flux 围绕**三条不可突破的架构铁律**设计：

1. **任务下发与能力供给分离**：Flux 负责任务编排、状态机与审核；Agent 自己带推理 loop；所需工具统一通过连接 Flux MCP「借」来。
2. **能力出口唯一**：只开一个 MCP Server（Streamable HTTP，单入口 `POST /mcp`），同时服务内置 Agent、桌面端与外部 Agent。
3. **共享上下文只有一份，在 Flux 侧**：Agent 的内部对话历史视为私有、随时可丢；切换 Agent 或重启节点不搬迁对话。

```mermaid
flowchart LR
    subgraph Clients["多端入口"]
        D["Electron 桌面工作台<br/>(Solo + IDE + PTY + Code - OSS)"]
        W["Web 工作台<br/>(React 19 + Monaco + xterm)"]
        M["Android 纸间端 (v0.9.70)<br/>(审批 / 双语听写 / 多模态)"]
        V["VS Code / VSCodium 扩展"]
        B["FluxBot 常驻助手<br/>(只读跟进 /api/v1/bot-links)"]
    end

    subgraph Core["Flux 核心服务 (FastAPI)"]
        AUTH["鉴权与安全边界<br/>(机主绑定 / Fail-Closed / CSRF / 本机 Tap 隔离)"]
        CTX["上下文与记忆引擎<br/>(Step 日志 / S1–S5 压缩 / Wiki / Dreaming)"]
        PROP["提案与验证闸门<br/>(Diff 审核 / 备份回滚 / 测试门禁)"]
        MCP["唯一 MCP Server<br/>(POST /mcp · 模式白名单 + 令牌能力位)"]
        GW["模型路由与密钥库<br/>(OpenAI & AC 双格式 / 内置模型 / RFC 9421 签名)"]
    end

    subgraph Runtimes["执行层与工作区"]
        DSH["内置 DSH 运行时<br/>(官方 SDK)"]
        SDK["外部 Agent SDK 候选<br/>(Claude / Codex / Gemini / OpenCode 等)"]
        WS["本地代码仓库与工作区"]
    end

    Clients --> AUTH --> Core
    MCP --> DSH & SDK
    GW --> DSH & SDK
    PROP --> WS
    CTX --> MCP
```

---

## 核心技术特点

### 1. 工具面单一真源与双层安全闸门
- **唯一权威清单**：所有 MCP 工具以 [`backend/flux/core/mcp/tools/__init__.py`](backend/flux/core/mcp/tools/__init__.py) 的 `TOOLS` 表为唯一真源（含 `context.boot`、`workspace.*`、`proposal.preview`、`design.*`、`memory.remember` 等）。
- **四档权限模式**：`plan` / `normal`（默认，fail-closed）/ `full` / `unattended`，叠加「模式白名单 + 令牌能力位」双闸门；落盘、`git commit` / `push`、读取原始密钥不向 Agent 开放工具。
- **纵深防御与云端机主绑定**：
  - 支持云令牌机主绑定（`cloud_owner`）与白名单校验，防止同云端下其他账号越权访问本机节点；
  - `/internal/llm-tap/*` 严格限制仅本机回环直连；写接口执行严格 Bearer / 同源 CSRF 校验；
  - `FLUX_ENV=server` 生产模式下默认 fail-closed 并关闭 `/docs` 与 `/openapi.json` 暴露面。

### 2. 结构化上下文工程与长期记忆
- **可审计压缩流水线**：从原始 `step` 事件日志出发，经 S1–S5 压缩流水线沉淀为「事实脊柱」与「验证账本」，兼顾长任务召回精度与 Token 成本，详见 [CONTEXT_DESIGN.md](docs/CONTEXT_DESIGN.md)。
- **三层项目记忆**：支持结构化项目记忆笔记（`project_memory_notes`）、主题化 Wiki 索引（`memory.wiki`）与 4 阶段离线 Grounded Dreaming（`memory.dream`）。

### 3. 多模型双协议路由与官方 SDK 运行时
- **官方 SDK 优先**：内置 DSH 通过官方 SDK 执行；外部 Agent 的 SDK 候选按节点显式启用，支持范围见 [官方 SDK 接入](docs/AGENT_SDK.md)（旧版 CLI 与 ACP 接入已标记废弃，仅用于既有节点过渡）。
- **双协议密钥库**：同一条密钥记录（`api_keys`）可分别配置 **OpenAI 格式端点**（`base_url`，供 Codex / OpenCode 等使用）与 **AC（Anthropic Compatible）格式端点**（`anthropic_base_url`，供 Claude Code 等使用），至少填一项即可按目标 Agent 协议自动路由。
- **内置模型与账号订阅**：支持内置国内模型目录、个人额度状态与 RFC 9421 设备签名网关，同时支持 Claude API Key 与独立的 ChatGPT 订阅授权。

### 4. 创作三分区与跨端生成式组件
严格划分三大创作区并禁止串区，配套 `flux creation zones|route|list|publish` CLI：
1. **交互页面**（`artifact.publish(type=page)`）：承载 3D / WebGL / Three.js / Canvas / 动画 / 交互式网页与生成式组件，支持沙箱运行与 `file_path` 磁盘直发；
2. **设计稿 / 画布**（`design.*` + `design.share`）：仅承载静态视觉稿与画板；
3. **文档**（`artifact.publish(type=doc)`）：结构化 Markdown 报告与技术方案。

Web / Electron 桌面端与 Android 端均内置 KPI 指标卡、对比柱状图、可排序数据表、交互式计划清单与规格确认卡等生成式组件。

### 5. 跨端体验与 Flux 生态协同
- **桌面工作台**：顶栏左中右分区导航、命令面板（`Ctrl/Cmd+K`）、Solo 双层宽敞输入与取消执行、IDE 文件树/全局搜索替换/源码管理/行内提案审核与回滚、真实 OS PTY 底部终端，以及一键切换同窗 Code - OSS 或独立 Flux IDE；支持 Windows / macOS / Linux（含 `.deb`）三端打包。
- **Android 纸间端（v0.9.70）**：离线/双语语音听写与键盘补录、多模态文件上传、FE-03 网络层基线（SSE 心跳/脱敏/鉴权重放）、FE-20 发布与签名基线，以及离线开源许可查看。
- **对接 FluxBot 常驻助手**：通过 `/api/v1/bot-links` 签发短期邀请码，将 Flux 中的进行中任务以**只读**方式授权给独立部署的 FluxBot 跟进状态、检查项与结果定位，做到人机工作台与 7×24 常驻自动化各司其职。

---

## 客户端与生态模块

| 模块 / 仓库 | 技术栈 | 定位与当前状态 |
| --- | --- | --- |
| `backend` | Python 3.12 + FastAPI + SQLAlchemy + Alembic | 核心服务、唯一 MCP Server、上下文/提案引擎、模型网关与 OpenAPI 契约 |
| `apps/desktop` | Electron + TypeScript | **主力跨平台桌面端**：托管本地 Python 服务、原生目录选择、账号云登录、Code - OSS 桥接、Windows/macOS/Linux `.deb` 打包 |
| `apps/web-dashboard` | React 19 + Vite + Monaco + xterm | **统一工作台前端**：桌面端与 Web 共用渲染层（Solo / IDE / PTY 终端 / 源码管理 / 能力与设置） |
| `apps/mobile-controller` | Android（Kotlin + Jetpack Compose） | **手机纸间控制端（v0.9.70）**：对话审批、中英听写、多模态上传、内置模型状态、Bot 跟进链接与多模块网络/发布基线 |
| `apps/vscode-extension` | TypeScript | VS Code / VSCodium 扩展：提案 Diff 审核与任务对话联动 |
| `apps/showcase-web` | React | 纯前端静态展示页（`make demo`，自带 mock 数据） |
| `apps/desktop-avalonia` | Avalonia + .NET 8 | **已下线（2026-12）**：暂停维护与发版，仅作归档保留 |
| *生态独立仓：FluxBot* | FastAPI + React + Docker | 独立演进的 7×24 常驻 Bot 助手后端与 Web 端（例程、多频道审批、持久工作卡、可接收 Flux 只读跟进） |
| *生态独立仓：FluxBot App* | Android（Kotlin + Jetpack Compose） | FluxBot 独立 Android 客户端（工作卡、可靠离线发送队列、Bot 独立云桌面看屏与接管） |

---

## 快速开始

### 1. 统一 Electron 桌面端（推荐）

桌面端由 **Electron + React 统一工作台**（`apps/desktop` + `apps/web-dashboard`）构成，自动托管本地 Python 后端服务。环境要求：**Node.js 22+** 与 **Python 3.12+**。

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

### 2. 独立后端开发与一键自检

```bash
# 1. 创建虚拟环境并安装依赖（Python >=3.10，推荐 3.12）
make setup

# 2. 复制环境变量模板（未配置的供应商密钥留空即可）
cp .env.example .env

# 3. 初始化数据库（本地默认 SQLite；也可用 make up 切到 PostgreSQL + Redis）
make migrate

# 4. 后端全量自检：ruff lint + format + OpenAPI 契约 + 迁移往返 + pytest
make verify

# 5. 启动后端，浏览器打开 http://127.0.0.1:8000/docs
make run
```

冒烟检查：

```bash
curl -s http://127.0.0.1:8000/api/v1/health/ready
```

### 3. 纯前端展示页（无需后端）

```bash
make demo     # http://127.0.0.1:5188（自带 mock 数据）
```

---

## Flux 助理与外部 Agent

### Flux 助理配置

手机端在助理对话右上角打开「助理设置」，可分别配置「助理对话」模型来源与「任务委派」执行 Agent/模型（留空时由助理自动选择可用路线）；已创建的任务会在独立会话中等待启动，并支持按标题或 ID 检索工作节点历史。

- **Claude 模型**：使用密钥库中的 Anthropic Console API 密钥。
- **ChatGPT 订阅**：通过独立的 Sign in with ChatGPT 授权启用 Responses API。首次授权在可打开浏览器的 Linux 或 WSL 环境中执行：

```bash
cd backend
python -m pip install 'PyJWT[crypto]'
PYTHONPATH=. python -m flux.core.model_gateway.chatgpt_sign_in primary --model YOUR_PLAN_MODEL
```

把 `YOUR_PLAN_MODEL` 替换为账号可用模型标识（可重复传入 `--model`）。自托管工作节点可先用 `--init-host` 生成主机 ID，并按 [OpenAI 自托管 VM 授权指南](https://developers.openai.com/siwc/token-sharing-open-source/self-hosted-vms) 将授权文件通过 SSH 传至 `FLUX_DSH_HOME/assistant/chatgpt/`（权限 `0600`，每个文件对应一个账号来源，仅由接收节点续期）。

- **节点安全与机主绑定**：工作节点开启访问令牌时，手机使用该令牌连接；通过 Flux 账号云访问节点助理时，节点管理员设置 `FLUX_ASSISTANT_CLOUD_OWNER_ID`（及 `FLUX_CLOUD_ALLOWED_USERS` / 机主绑定配置，见 [`deploy/flux-server.env.example`](deploy/flux-server.env.example)）限定实际使用者。

### 外部 Agent

查看 [官方 SDK 接入](docs/AGENT_SDK.md) 获取完整支持矩阵、OpenCode Go 与密钥库模型配置说明。

---

## 文档地图

| 文档 | 说明 |
| --- | --- |
| [`apps/desktop/README.md`](apps/desktop/README.md) | Electron 桌面端开发、测试、同窗/独立 IDE 与三端打包指南 |
| [`docs/AGENT_SDK.md`](docs/AGENT_SDK.md) | 官方 Agent SDK 接入矩阵、OpenCode Go 与模型配置 |
| [`docs/CONTEXT_DESIGN.md`](docs/CONTEXT_DESIGN.md) | 上下文机制设计（step / S1–S5 压缩 / 脱敏 / 验证账本） |
| [`docs/FLUX_TARGET_ARCHITECTURE.md`](docs/FLUX_TARGET_ARCHITECTURE.md) | 目标架构与演进方向 |
| [`docs/Flux_Master_Spec_v0.1.md`](docs/Flux_Master_Spec_v0.1.md) | 核心规格文档 |
| [`docs/openapi.json`](docs/openapi.json) | 后端 OpenAPI 契约（由 `make openapi` 导出并随代码提交） |
| [`docs/interface-coverage.md`](docs/interface-coverage.md) | 桌面端界面交互验收记录 |
| [`docs/brand/`](docs/brand/) | 纸间版折纸 F 标志与 Android 图标品牌资源 |

---

## 工程约定与常用校验

- `backend/flux/api/` 只做协议转换与鉴权边界，业务逻辑位于 `backend/flux/core/`；外部集成走 Connector；密钥仅由 Provider 内部读取，绝不下发 Agent、绝不写入仓库。
- 提交信息使用 `feat:` / `fix:` / `docs:` / `chore:` 前缀；参与开发请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 常用校验命令：

```bash
make verify                                  # 后端 ruff / OpenAPI 契约 / 迁移 / pytest
npm --prefix apps/web-dashboard test         # Web 工作台单元测试 (Vitest)
npm --prefix apps/web-dashboard run build    # Web 工作台构建与类型检查
npm --prefix apps/desktop test               # Electron 桌面端测试
```

---

## 开源许可

Flux 的自有代码和随附文档采用 [MIT 许可证](LICENSE)。你可以商用、修改、再分发，也可以把它集成到闭源产品中；分发软件副本或其实质性部分时，请保留版权声明和许可声明。

第三方组件、字体和图标适用各自的授权条款，详见 [第三方声明](THIRD_PARTY_NOTICES.md)。源码许可不提供托管服务、模型订阅、API 密钥或调用额度。

Android 端可在登录页底部或「我的 → 更多设置 → 开源许可」离线查看完整许可与第三方声明。
