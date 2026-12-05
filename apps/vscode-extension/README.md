# Flux IDE 内置扩展

这是 **Flux IDE** 自带的内置扩展。Flux IDE 以 VSCodium 发行版为底座做深度品牌化，
开箱即带 Flux Dark 主题、简体中文界面和 Flux 后端连接能力——不是「在官方 VS Code 里装个插件」。

> 构建、供应链钉死、更新通道与签名状态见
> [`docs/FLUX_IDE.md`](https://github.com/qiuli55/flux/blob/main/docs/FLUX_IDE.md)。当前版本需手动检查 / 更新；
> CI 构建产物未签名，仅供内测验收，不可作为正式发行包外发。

扩展提供：

- **Flux 欢迎视图**：活动栏侧栏最上方，显示后端连接状态，一键打开文件夹 / 检查连接 /
  设置服务器地址 / 回到 Flux 桌面端
- **项目视图**：拉取 `GET /api/v1/projects`
- **任务视图**：拉取 `GET /api/v1/tasks`，按状态显示图标
- **任务面板**：查看消息、发送消息、开始 / 取消任务，并订阅 `GET /api/v1/tasks/{id}/stream` 的 SSE 事件
- **提案视图**：拉取 `GET /api/v1/workspace/changes`，按 待审 / 已接受 / 已应用 三态展示 Virtual Workspace 提案
- **原生差异审查**：点击提案在编辑器 diff 视图中查看改前 / 改后内容（虚拟文档，不落临时文件）
- **审查动作**：接受、拒绝（可填原因）、应用（真实写入磁盘前弹窗确认）、回滚
- **代码智能**：补全、悬停、跳转、重命名、诊断与 AI 行内补全，全部由 Flux 后端统一提供
- **状态栏**：显示与 Flux 后端的连接状态

## 配置

| 配置项 | 说明 | 默认 |
| --- | --- | --- |
| `flux.serverUrl` | Flux 后端地址（不带 `/api/v1`） | `http://127.0.0.1:8000` |
| `flux.token` | Bearer 令牌，对应服务端 `FLUX_AUTH_TOKEN` | 空 |
| `flux.projectId` | 默认项目 ID | 空（用第一个项目） |

Flux IDE 由桌面端拉起时，后端地址会以 `FLUX_SERVER_URL` 环境变量下发，优先级高于用户设置。

## 命令

- `Flux: 新建任务`
- `Flux: 刷新`
- `Flux: 设置服务器地址`
- `Flux: 检查连接`
- `Flux: 查看提案差异`
- `Flux: 接受提案`
- `Flux: 拒绝提案`
- `Flux: 应用提案`（写入磁盘前有确认弹窗）
- `Flux: 回滚已应用变更`
- `Flux: 回到 Flux 桌面端`（在 IDE 安装目录上一级或 PATH 中查找 `Flux.Desktop`）

## 提案流转

```
pending ──接受──▶ accepted ──应用──▶ applied ──回滚──▶ rolled_back
   └────拒绝────▶ rejected
```

在「提案」视图中：待审条目有内联的接受 / 拒绝按钮，已接受条目有内联的应用按钮，
已应用条目有内联的回滚按钮；`Ctrl/Cmd + 点击` 可多选后批量操作。
后端 `expired` 提案无法应用（服务端返回 409），需由 Agent 重新提案。

## 开发

```bash
npm install
npm run typecheck
npm test             # 自动发现并运行 .test-dist/tests 下全部纯逻辑单测
npm run build        # 产出 dist/extension.js
npm run package      # 产出 flux-vscode-0.1.0.vsix
```

调试时也可以把 vsix 装进 VSCodium：

```bash
codium --install-extension flux-vscode-0.1.0.vsix --force
```

完整 Flux IDE（主题、中文语言包、品牌化 `product.json`、应用图标）由
`scripts/build_flux_ide.sh` / `scripts/build_flux_ide_win.ps1` 组装。
