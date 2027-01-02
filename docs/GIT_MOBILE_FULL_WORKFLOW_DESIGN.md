# Flux 手机端 · 对话内完整 Git 工作流设计（交给 Claude Code / MiniMax-M4）

2026-12-17 · 后端正在并行补齐多仓库与 fetch/pull/push/log（子代理交付后以其实测样例为准），
本轮已就绪的接口见 `GIT_V1_FRONTEND_HANDOFF.md`。本文只讲手机端怎么设计、怎么和聊天页结合。

## 一句话

在聊天页输入框旁放一个**分叉图标**（Git 分支符号），点开是三层结构：**选仓库 → 选分支 → 做操作**；
当前仓库与分支以小胶囊常驻在输入框上方，Agent 的任务、审阅提交、推送都围绕它进行。

## 入口与层级

```
输入框工具条： [+]  [🛡 权限]      ……      [⑂ Git] [Agent] [模型] [占用环] [↑]
                                    ↑
                        分叉图标（当前仓库有改动时右上角带小圆点）

点开 → Git 弹层（SheetFrame，半屏起）
┌──────────────────────────────┐
│  Git                    ✕    │
│  已绑定 GitHub：@qiuli55 ✓   │  ← 识别绑定账号；未绑定显示「绑定 GitHub」入口（跳连接器）
├──────────────────────────────┤
│  本地仓库                     │
│  ● flux        main   ●有改动 │  ← 行：名称 / 当前分支 / 脏标记
│  ○ learn-site  gh-pages      │
│  GitHub 仓库                  │
│  ○ qiuli55/notes   仅远端 → 克隆│
├──────────────────────────────┤
│  选中仓库后 → 仓库面板        │
│   分支  main ▾   （可切换/新建/删除）
│   状态  2 已暂存 · 3 未暂存 · 1 未跟踪
│   操作  拉取 / 推送 / 提交 / 提交已审核改动 / 日志 / 建 PR
└──────────────────────────────┘
```

- **未选仓库**：弹层停在仓库列表；底部提示「选择一个仓库后即可操作」。
- **已选仓库**：再点分叉图标直接进仓库面板；列表入口收在面板顶部的「切换仓库」。
- **胶囊**：输入框上方显示 `⑂ flux · main`，点击重开面板；脏或有未推送提交时加圆点。

## 三层各自怎么设计

### 1. 仓库列表

- 两个分组：**本地仓库**（服务端已登记、有 worktree）与 **GitHub 仓库**（已绑定账号下、仅远端）。
- 行信息：名称、当前分支、脏标记、来源图标；GitHub 仓库行尾是「克隆到本地」动作。
- 顶部搜索；空态分三种：没有本地仓库 / 未绑定 GitHub / 账号下没有仓库，各给一句可读原因。
- 克隆是**远端写操作**：点「克隆到本地」出确认层（目标目录、默认分支），进行中禁用其它操作。

### 2. 分支选择器

- 当前分支置顶高亮 + 勾选；其余按最近提交时间排，显示 upstream 与 ahead/behind（拿不到就不显示）。
- 搜索框；「新建分支」输入名称（校验非法字符、以 `-` 开头等），基于当前分支创建并切换。
- 删除分支放在行的溢出菜单里，**当前分支与主分支（main/master）禁用**，并出确认层。
- 切换分支前若有未提交改动：拒绝并说明（不做自动 stash），给出「查看改动」入口。

### 3. 仓库面板（操作区）

| 操作 | 形态 | 安全要求 |
|---|---|---|
| 状态 | 顶部摘要 + 文件列表（已暂存 / 未暂存 / 未跟踪分组） | 只读 |
| 差异 | 点文件看 Diff（沿用审阅页的 Diff 规范） | 只读 |
| 暂存 / 取消暂存 | 文件行右侧动作；支持「全部暂存」 | 本地写，立即生效并刷新状态 |
| 提交（手工） | 底部弹层：已暂存文件清单 + 提交说明 | 只提交已暂存内容；空暂存区禁用 |
| 提交已审核改动 | 走审阅记录流程（`GIT_V1_FRONTEND_HANDOFF.md`） | 只提交确认框里的文件集合 |
| 拉取 | 按钮 + 结果提示 | 有未提交改动时后端会拒绝，原样展示原因 |
| 推送 | 按钮 → 确认层（上游分支、领先提交数） | **禁止 force**；无上游时提示先设置 |
| 日志 | 最近提交列表（sha 短码 / 标题 / 作者 / 时间），点开看详情 | 只读 |
| 建 PR | 仅当仓库远端是 GitHub 且已绑定 | 先推送当前分支；确认层展示 head/base 与标题 |

远端写操作（推送、建 PR、克隆、删分支）**一律先出确认层**，写清楚「会发生什么」再点确认。

## 和聊天页的关系

- 任务与仓库绑定：当前选中的仓库决定任务关联的项目（`project_id`），任务产生的提案、审阅提交都落在该仓库。
- 胶囊常驻让用户随时知道「Agent 正在改哪个仓库的哪个分支」。
- Agent 完成后，任务卡片上的「本次任务改动」入口直接进入审阅页（见 `GIT_V1_MOBILE_DESIGN_BRIEF.md`），
  审阅页顶部的仓库/分支信息与胶囊一致。
- 推送、建 PR 成功后，在对话里插入一条轻量系统消息（如「已推送到 origin/main · 3 个提交」），
  方便回溯；失败也在对话里留一条可读原因。

## 状态矩阵

| 状态 | 表现 |
|---|---|
| 未绑定 GitHub | 仓库列表只显示本地仓库 + 「绑定 GitHub」入口 |
| 没有本地仓库 | 空态 + 「从 GitHub 克隆一个仓库」 |
| 加载中 | 骨架屏，不闪 |
| 离线 | 保留上次列表与胶囊，操作禁用并标注「离线」 |
| 脏工作区切换分支 / 拉取被拒 | 原样展示后端原因 + 「查看改动」 |
| 推送无上游 / 未确认 | 提示并禁用确认按钮 |
| 操作进行中 | 对应按钮进行态，重复点击不产生第二个请求 |

## 视觉与动效（项目规范）

- 沿用 `V2Colors` / `FluxTheme` 纸感体系；弹层与菜单复用 `SheetFrame` / `FluxPickerMenu` / `FluxMenuRow`，**不要 Material 默认样式**。
- 分叉图标用线性图标，颜色随状态：默认 `ink(.62f)`，有改动时 `accent`，有未推送提交时加小圆点。
- 动效只服务状态：面板层级切换用共享轴向滑入、列表项错峰入场（≤ 240ms）、操作成功时胶囊短暂高亮；减少动效时全部降级。
- 触控目标 ≥ 44dp；列表滚动跟手；Diff 不嵌套滚动。

## 落地位置

- `data/FluxApi.kt`：新增仓库/分支/操作方法与模型（忽略未知字段）。
- `ui/v2/` 新增 `V2GitPanel.kt`（三层结构）+ `V2GitState.kt`（ViewModel 状态与幂等请求），入口挂在 `V2Chat.kt` 输入框工具条与 `V2AppViewModel.kt`。
- JVM 单测覆盖：仓库列表三分组、未绑定 GitHub、分支新建/删除守卫、脏工作区拒绝、推送确认与无上游、离线。
- **不要本地跑 Gradle**，构建与签名由 GitHub Actions 完成；真机截图（竖屏 + 平板横屏）随交付附上。

## 接口对应（后端并行开发中）

已就绪：`/git/status`、`/git/diff`、`/git/branches`、`/git/checkout`、`/git/stage`、`/git/unstage`、`/git/commit`、
`/git/review/preview|commit|receipt`、`/github/status`、`/github/repos`、`/github/repos/{owner}/{repo}/branches`、`/github/repos/{owner}/{repo}/pulls`。
本轮新增（子代理交付后给样例）：`GET /git/repos`、`POST /git/repos/clone`、`GET /git/log`、`POST /git/fetch|pull|push`、`POST /git/branch/delete`，
以及全部 `/git/*` 端点的可选 `project_id` 参数。**前端先按上面这些路径写，不要自造接口**；契约有出入时先回报再改。

## 后端实测样例（候选 `8f1df67`，已部署）

> 以下均为子代理在真实临时仓库上跑出的响应，前端按此对接；字段拿不到时为 `null`，不要编造。

### `GET /api/v1/git/repos`

`metadata` 里 `github_connected` / `github_login` / `github_error` 表示绑定状态；未绑定时只返回本地仓库。

```json
{ "source": "local", "name": "脏仓库", "project_id": "566ea5a1-…", "path": "/tmp/…/dirty-repo",
  "remote_url": null, "branch": "main", "detached": false,
  "has_uncommitted_changes": true, "can_open": true, "reason": null }
```

GitHub 条目：`source=github`、`project_id=null`、`path=null`、`owner` / `repo` / `full_name` / `default_branch` / `private` / `clone_url`，
`can_open=false`、`reason="GitHub 仓库尚未克隆到本地，请先克隆"`。

### `POST /api/v1/git/repos/clone` `{owner, repo, branch?}`

- 目录已存在 → 409 `data.reason=directory_exists`（带 `path`）
- 未绑定 GitHub → 503 `code=configuration_error`，`data.hint` 提示先登录
- 非法仓库名（如 `../evil`）→ 422
- 成功 → `data` 含 `project_id` / `name` / `path` / `repository` / `remote_url` / `branch`

### `POST /api/v1/git/fetch` `{project_id}`

→ `data {action:"fetch", output, branch, upstream}`；无远端 → 409 `no_remote`。

### `POST /api/v1/git/pull` `{project_id}`

工作区脏 → 409 `data {reason:"dirty_worktree", files:[…]}`（不自动 stash）；无上游 `no_upstream`；分离 HEAD `detached_head`；
成功 → `data {action:"pull", output, branch, upstream}`（`--ff-only`，分叉时返回 `git_failed` 并带 git 原文）。

### `POST /api/v1/git/push` `{project_id, confirm, force?}`

- 缺 `confirm=true` → 409 `confirm_required`
- `force=true` → 422 `force_not_allowed`（永远禁止）
- 无上游 → 409 `no_upstream`（带 `branch`）
- 成功 → `data {action:"push", output, branch, upstream}`

### `GET /api/v1/git/branches?project_id=…`

```json
{ "current": "main", "detached": false, "locals": ["main"],
  "branches": [ { "name": "main", "current": true, "upstream": "origin/main", "ahead": 1, "behind": 0 } ] }
```

### `GET /api/v1/git/log?project_id=…&limit=3&path=`

→ `data {entries:[{sha, short_sha, author, date, subject}], path, limit}`；`path=../etc` → 422。

### `POST /api/v1/git/branch/delete` `{project_id, name}`

主分支 → 409 `protected_branch`；当前分支 → 409 `current_branch`；`name="-D"` → 422；成功 → 返回更新后的分支列表（未合并分支用安全删除，会 `git_failed`）。

### 多仓库路由错误

- 项目未配置 `metadata.worktree` / `metadata.path` → 400 `data.reason=no_workspace_root`（**不会回退到默认目录**）
- 目录不存在 → 422 `workspace_root_unavailable`；项目不存在 → 404
- 查询参数与请求体 `project_id` 不一致 → 422
