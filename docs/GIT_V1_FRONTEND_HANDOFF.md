# Flux Git 审阅提交 · 前端实施说明（交给 Claude Code / MiniMax-M4）

2026-12-17 · 后端已完成并部署（候选提交 `8eaacc7`），本文是前端接入的全部契约与验收口径。

## 目标

用户在任务详情里看清「这次 Agent 任务改了什么、验证了什么」，只提交**自己确认过的那份改动**。
Windows 端负责项目仓库与 Git 执行，平板负责审阅、确认与拿回执。自动推送、开 PR、合并不在本轮范围。

## 后端已就绪的接口（真实样例）

统一封装 `{success, code, message, data, metadata}`；失败时 `code` 为 `bad_request` / `conflict` 等，`data` 里带 `reason`。
所有请求都走现有鉴权（与其它 `/api/v1` 相同）。

### 1. 生成提交预览（冻结审阅记录）

`POST /api/v1/git/review/preview`

```json
// 请求
{ "task_id": "16f39865-f428-4843-a4e3-17bea4a62a44" }

// 响应 data
{
  "review_id": "7982f7cf-f90d-43ec-9a16-d0fbdf737d0a",
  "project_id": "80238a9b-07c7-4cbb-a796-a9720642a9b5",
  "task_id": "16f39865-f428-4843-a4e3-17bea4a62a44",
  "branch": "main",
  "base_head": "ed7b47482927b8b9486856ee266b737abd82e240",
  "files": [
    { "path": "src/app.py", "kind": "modify", "blob": "8c1384d825dbbe41309b7dc18ee7991a9085c46e", "mode": "100644" }
  ],
  "change_ids": ["7af50b43-d645-4028-a87a-8c99e295325e"],
  "test_batch_id": null,
  "test_exit_code": null,
  "workspace_root": "/tmp/tmpx2jumn6x/project",
  "created_at": "2026-12-16T16:39:28.447310",
  "can_commit": true,
  "reason": null
}
```

`kind` 取值 `create` / `modify` / `delete`（delete 的 `blob` 为 null）。`can_commit=false` 时 `reason` 是可读原因，
例如「`src/app.py` 在确认后被改动，请重新审阅差异」。拿不到预览时的典型原因：`no_project`（任务未关联项目）、
`not_a_git_repo`、`no_applied_changes`（还没有批准并应用的提案）。

### 2. 确认提交（幂等）

`POST /api/v1/git/review/commit`

```json
// 请求
{ "review_id": "7982f7cf-…", "request_id": "demo-request-0001", "message": "feat: 按审阅记录提交 src/app.py" }

// 响应 data
{
  "request_id": "demo-request-0001",
  "review_id": "7982f7cf-…",
  "state": "committed",
  "commit_sha": "3c24e9e0c2ab28785e97a95374adca985027bbe6",
  "reason": null,
  "created_at": "2026-12-16T16:39:28.460671+00:00"
}
```

- `request_id` 由客户端生成（UUID），**重试必须复用同一个**，后端据此去重。
- 同一 `review_id` 被另一台设备用新的 `request_id` 确认时，后端返回同一个 `commit_sha`，不会多出提交。
- 被拒绝时返回 `conflict`（或 `bad_request`），`data.reason` 可能是 `head_moved`、`content_changed_after_review`、
  `staged_content_changed`；**HEAD、索引、工作区都保持不变**，前端应提示「文件已变化，请重新审阅」并提供「刷新预览」入口。

### 3. 查询回执

`GET /api/v1/git/review/receipt?review_id=…&request_id=…` → `data` 为回执或 `null`。
用于断网重连、切换设备、响应丢失后的状态查询。

## 需要实现的界面

### 共用流程（Web 与 Android 一致）

1. 任务详情新增入口「本次任务改动」：显示项目、分支、基线 HEAD（短码）、文件增删改列表、逐文件 Diff、提案修订、测试结果（批次与退出码，没有就显示「未关联测试批次」）。
2. 「生成提交预览」→ 调 preview。`can_commit=false` 时禁用提交按钮，把 `reason` 原文展示，并给出「重新审阅 / 刷新预览」。
3. 提交确认框：列出**预览里的文件集合**（提交内容就是确认框里的集合）、提交说明输入框、主按钮「提交已审核改动」。
4. 提交中按钮进入进行态；**重复点击复用同一 `request_id`**，不要重新生成。
5. 成功后显示回执：完整 `commit_sha`（可复制）、父提交（`base_head`）、提交时间；任务详情里保留「提交回执」入口，可再次打开。
6. 失败 / 超时：先用同一 `request_id` 查询回执，查不到再提示重试（重试仍用同一 `request_id`）。
7. 离线：保留上次看到的预览与回执并标注「离线」；恢复连接后先重新查询回执或预览再允许操作。

### Web（`apps/web-dashboard`）

- 入口文件：`src/components/GitPanel.tsx`、`src/components/ide/ProposalVerification.tsx`、`src/api/client.ts`（沿用现有 `getData` 封装，新增三个方法与类型）。
- 复用现有状态、差异与人工暂存面板；本轮**只新增任务到本地 commit 的链路**，不要重做 Git 面板。

### Android（`apps/mobile-controller`）

- 入口：`app/src/main/java/top/qiuli55/flux/mobile/data/FluxApi.kt`（新增三个方法与模型）、
  `ui/v2/V2AppViewModel.kt`、`ui/v2/V2TaskEventCards.kt`（挂在原任务卡片上）。
- 卡片内展示：文件数、测试退出码、「提交已审核改动」按钮；点击后进入全屏或半屏审阅页。
- **不要在本地跑 Gradle 构建**（机器只有 3.7GB 内存），只写代码与 JVM 单测，构建由 GitHub Actions 完成。

## 设计要求（项目规范，长期有效）

- 动手前先参考成熟设计规范（Apple HIG / Material Design / Fluent）与优秀产品；**拒绝紫蓝渐变、无意义玻璃拟光等模板感**。
- 组件优先用成熟社区组件库，再按项目风格定制；Web 沿用现有 `--fx-*` 主题变量与 `shell/ui` 组件，Android 沿用 `V2Colors` / `FluxTheme` 与现有卡片语言（参考 `ui/v2/V2ComposerMenus.kt` 的卡片菜单）。
- 动效参与信息表达：入场、状态变化、列表更新与手势反馈明确且克制；不要无意义持续动画。
- 必须以**真机触控、滚动跟手、低功耗与稳定帧率**验收，不能只看桌面录屏。信息层级、可读性、分类与留白同样重要。
- 错误文案用后端原文（中文），不要自己编造原因。

## 验收口径（对应跨端验收单）

- W3 断网：切断后同一请求失败，界面保留上次状态或显示离线；修正提案仍待审核。
- W4 重连：重新读出同一修订，逐文件核对 Diff，两端显示同一成功批次。
- W5 确认提交：两端拿到同一完整 SHA，直接父提交为基线 HEAD，从基线起只多一个提交；提交只含确认框里的文件。
- W6 审核后同文件编辑：两端看到「文件已变化，请重新审阅」与路径；HEAD 不变，人工标记留在磁盘；刷新后旧确认不可复用。

## 约束

- 只改前端（`apps/web-dashboard`、`apps/mobile-controller`），**不要动 `backend/`**；后端契约如需变更，先回报。
- Web 侧测试用 `npm --prefix apps/web-dashboard test`；Android 侧只写 JVM 单测（`./gradlew testDebugUnitTest` 交给 CI）。
- 提交信息用中文，不加署名行；不要改版本号（发版由主对话统一处理）。
