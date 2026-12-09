# 规格修订指令（2026-12-02）

> 给 Croli（Claude Code）执行。依据：[产品审阅-2026-12-02.md](产品审阅-2026-12-02.md)（下称「审阅」）、[SPEC_BRIEF.md](SPEC_BRIEF.md)、[ARCHITECTURE_FIX.md](ARCHITECTURE_FIX.md)、[README.md](README.md)、`规格/00–07`、[账号服务改动方案-草稿.md](账号服务改动方案-草稿.md)（第三版，下称「账号服务方案」）、`规格/07-第5节-前端工程约定-草稿.md`（下称「开发草稿」），以及 @产品 2026-12-02 转达的用户拍板。
> 本文件只是修订指令，不改任何规格；规格由 Croli 按本文件逐个文件修改。

---

## 0. 总则

### 0.1 目标

把 `规格/00–07` 与 `README.md` 改到和用户、产品 2026-12-02 的拍板（第 0.3 节 A–F）、审阅中的必改项一致；补齐 07 缺失的 SR-01–SR-04、收尾说明和「前端工程约定」；README 加「落地规格索引」。

### 0.2 执行规则

1. **原地修改**。只改本文件点名的位置，以及为保持一致必须连带修改的位置。
2. **不删除正确内容**。被推翻的写法改写成新口径；整段过时的内容改写，不留「已删除」的空壳。确实要移除的行（例如邮件链接深链），在同一节用一句话说明「为什么不做」。
3. **跨文件一致**：
   - 06 的用例编号（`AC-…`）**不改已有编号**，新增用例按第 0.5 节分配的编号写，不重排。
   - 04 第 2.2 节的接口编号 `#1–#94` **不改号**；新增接口按第 0.4 节接 `#95–#110`；改了状态或路径的接口保留原编号。
   - 07 的工作包编号不改；新增包按第 0.6 节编号。
   - 每改完一个文件，用 `rg` 检查本文件第 0.4–0.7 节里的数字（接口数、用例数、包数）在该文件中是否一致。
4. **不用 git**：不提交、不建分支、不开 PR。
5. **不修改** `/workspace/flux-spec-ref` 与 `/workspace/flux` 里的任何文件。需要看 main 的代码时只读：`git -C /workspace/flux show <提交>:<路径>`（不 checkout，不改工作区）。可用提交：`a1b9fcd`（审阅所用 main，含 #66–#69）、`fae0571`（#71 合入 main，2026-12-02 01:12，UTC+8，含 #70/#71）。
6. 每个文件一轮：按本文件第 1–9 节的顺序，一轮处理一个文件；第 0 节是所有文件共用的定义，每轮都要先读。
7. 签名只写**官方证书的 SHA-256 指纹**，任何口令、keystore 内容都不写进规格。
8. 引用标注：规格默认引用仍指 `4a1804f`。本次刷新或新增的 main 引用，在行内写明提交，例如 `tasks.py:840`（main `fae0571`）。
9. 「已存在／待新增（提议）／规格决定」三种标注照旧；本次新出现、仍需产品确认的写「待产品确认」。


### 0.3 已定决定（2026-12-02，全部为最终口径）

**A. 视觉：采用「纸间」，深色与浅色两套都要。**
规格里凡是把「纸间」写成未确认、和黑白主题冲突、或还在等拍板的地方，一律改成「已确认」。颜色只以 `规范/设计令牌.json` 为准（真实路径见 D4）。FE-01 可以直接定色值，DS-01、QA-04 的视觉基线不再暂停。

**B. 推送、连接器、中转和任务排队放进 B 机账号服务；电脑关机时手机不能卡住。**
删除所有「不改账号服务」「CL 包只出 OpenAPI、不写实现」的说法。CL 包按正常开发包分派。账号服务代码放在私有仓库 `qiuli55/flux-cloud`，按包提 PR（见第 0.3 节 F）。「电脑关机时手机不卡住」按决定 E、F 落地。

**C. 账号服务新接口的统一约定。**
1. 账号服务**新增的 App 专属接口**全部放在 `/api/app/*` 下，统一返回**五段式信封**（`success`、`code`、`message`、`data`、`metadata`，与 04 第 1.3 节相同）。已有的账号身份接口（#1–#11，都在 `/api/auth/*`）保持原路径、原格式，不迁到 `/api/app`。
2. 账号级连接器用 `/api/app/connectors/{connector_id}`，避免和账号服务已有的 `DELETE /api/connectors/github` 冲突。
3. App 的新中转地址是 `{cloud}/api/app/devices/{device_id}/p/...`。中转要透传 `Idempotency-Key` 和 `X-Request-Id`；`X-Request-Id` 缺省时由服务端生成，并在响应头带回；回传 `Retry-After`。旧地址 `/api/devices/{device_id}/p` 保留给旧版 App，新 App 不再使用。注意：现有设备代理只转发 `content-type`、`accept`、`accept-language` 三个请求头（`scripts/device_agent.py:42`、`90-94`），透传时要同时改这份白名单（flux 仓库，BE-10 与 CL-02 联调）。
4. 电脑调用账号服务时，用**按账号隔离的设备令牌**：一个设备令牌只能读写所属账号的数据，路径里的 `device_id` 必须和令牌对应（沿用现有 `device_token`：`device_agent.py:15-16`、`75-83`；`backend/flux/cloud/memory_sync.py:39-44`）。
5. 手机上传到账号服务的排队素材**保留 24 小时**，**每个用户上限 200 MB**。

**D. 开发提出、产品确认的修正。**
1. 04 第 1.4 节「收到 401」一行改为：「只有发送消息在续期后带幂等键重发一次」；其他写请求不自动重发（与 03 第 4.3 节一致，对应审阅第 1 节第 11 项）。
2. 从 04 和 00 第 7.2 节删除邮件链接与 App Links 方式的登录、验证、重置，保留「邮箱 + 验证码」。不需要 `assetlinks.json`。
3. 07:567（BE-06「不含」）改为「做技能管理（FE-21）」，07 补上 FE-21 包。
4. 设计令牌文件的真实路径是 `规范/设计令牌.json`（`/workspace/flux-app-redesign/规范/设计令牌.json`）。规格和草稿里写成其他路径的，全部改过来。

**E. 首版没有云端 Agent（覆盖决定 B 里「手机闭环」的一部分）。**
1. **账号服务从不调用模型**。电脑关机时，手机没有能用的模型。
2. 删除所有「电脑关机也能完成整理、创作」一类承诺。已知位置有 01:1690、01:2167、01:2179、README:183、README:190；每个文件都要用 `rg -n "闭环|不要求电脑|无需桌面|不以桌面|电脑在线|电脑关机"` 全部找出来改。
3. 改为：**不需要模型的功能照常可用**，包括导入（系统分享收素材、网页提取存成创作草稿）、已缓存创作的预览和轻量编辑、提醒、通知，以及查看历史、本地草稿等。
4. **需要模型的任务进入账号服务的排队**。界面显示「电脑不在线，开机后自动处理」；电脑开机后自动执行；完成、失败或过期时发通知；用户可以查看排队状态，也可以取消。可以排队的范围由 F 收窄。

**F. 账号服务改动方案（第三版）中已拍板的事项（2026-12-02 01:33，UTC+8，@产品）。**
来源：`/workspace/flux-app-redesign/账号服务改动方案-草稿.md`（下称「账号服务方案」）文首「第三版变更」。这份方案的其余部分仍标「待 @产品 确认」；规格里的账号服务接口、状态和数字**以它为准**。凡是和它不一致的地方，本简报第 0.8 节逐条写明。
1. **P1** 全站排队空间上限 1 GB，首版按个人使用来规划。空间满（达到全站上限或触发磁盘保护）时返回 507 `queue_storage_full`，提示「云端排队空间已满，请稍后或打开电脑处理」，**绝不静默丢任务**。上传失败时不建任务，App 把素材和任务留在本机。
2. **P2** 新增通知类型 `queue_done`、`queue_failed`、`queue_expired`，所有排队任务（含整理）统一用这三种。电脑在线、直连完成的任务不推送。
3. **P3** 排队任务结束后记录保留 7 天；通知保留 30 天。
4. **P4** 网页提取**在手机本地完成**（清洗 HTML、转成 Markdown 或单文件 HTML），结果直接存成创作草稿，不排队，也不依赖电脑。#49 首版不调用。
5. **P5** 首版能排队的类型只有 `organize`、`create_doc`、`create_page`、`create_design`。**普通对话和助理消息不排队**：电脑不在线时显示「电脑不在线」，消息留在草稿里。
6. **P6** 默认任何一台接受排队的电脑都能领取任务，手机也可以指定某一台。
7. **P7** 单个文件上限 50 MB。
8. 推送：Firebase 项目定下来之前，账号服务的推送通道默认关闭（provider `none`），通知照常入库，App 靠拉取得知。FCM 只是可选通道之一。Firebase 项目和凭据由用户决定（账号服务方案第 13 节 U1），规格里写「待用户确认」。
9. 改密码和注销沿用账号服务已有接口：改密码是 `POST /api/auth/password`（请求带 `refresh_token` 时只踢掉其他端），注销是 `POST /api/auth/logout/token`。

### 0.4 接口编号与计数（修订后）

**改状态或改路径（保留原编号）**

| # | 修订后 | 状态 | 依据 |
|---:|---|---|---|
| 4 | `GET {cloud}/api/devices` 不变（旧版 App 与过渡期用）。新 App 改用 #105 | 已存在 | 账号服务方案 6.2 |
| 5 | `POST {cloud}/api/auth/register/send-code`，请求 `email`。发送注册验证码，重发也调用它 | 已存在（main 客户端调用） | `apps/mobile-controller/app/src/main/java/top/qiuli55/flux/mobile/data/Account.kt:240-245`（main `a1b9fcd`；审阅记为行 242） |
| 6 | `POST {cloud}/api/auth/register/token`，请求 `email`、`username`、`password`、`code`（邮件服务关闭时可省略）。成功返回与 #1 相同的会话 | 已存在（main） | `Account.kt:247-262`（审阅记为行 254） |
| 7 | `GET {cloud}/api/auth/mail-status`，响应 `enabled` | 已存在（main） | `Account.kt:237-238`（审阅记为行 238） |
| 8 | `POST {cloud}/api/auth/password/forgot`，请求 `email`。发送重置验证码 | 已存在（main） | `Account.kt:264-269`（审阅记为行 266） |
| 9 | `POST {cloud}/api/auth/password/reset`，请求 `email`、`code`、`new_password` | 已存在（main） | `Account.kt:271-283`（审阅记为行 276） |
| 10 | `POST {cloud}/api/auth/password`（改密码；带 `refresh_token` 时只踢掉其他端） | 已存在（账号服务；App 首次调用） | 账号服务方案 6.1 |
| 11 | `POST {cloud}/api/auth/logout/token`（注销当前 refresh token） | 已存在（账号服务；App 首次调用） | 账号服务方案 6.1 |
| 82 | `GET {cloud}/api/app/connectors/directory` | 待新增（提议） | 决定 C；账号服务方案 6.3 |
| 83 | `POST {cloud}/api/app/connectors/{connector_id}/oauth/start`，返回 `attempt_id`、`authorize_url` | 待新增（提议） | 决定 C；审阅 C9 |
| 84 | `GET {cloud}/api/app/connectors/{connector_id}/oauth/attempts/{attempt_id}`：App 回跳后查询本次授权的结果。服务方回调走账号服务自己的 HTTPS 地址（服务端处理 `code`，App 不调用，不计数） | 待新增（提议） | 审阅 C9：App 只打开授权页、接收结果，**不接触 `code`**。账号服务方案 6.3 写的是 App 调 `POST …/oauth/callback`，与 C9 不一致，需开发改方案（见第 0.8 节 H9） |
| 85–90、92 | 前缀由 `{cloud}/api/` 改为 `{cloud}/api/app/`：`/api/app/notifications`（参数 `kind`、`limit`、`page_token`、`since`）、`/api/app/notifications/{item_id}`、`/api/app/notifications/read`、`/api/app/notifications/unread-count`、`/api/app/notification-preferences`（GET、PUT）、`DELETE /api/app/reminders/{reminder_id}` | 待新增（提议） | 账号服务方案 6.4 |
| 91 | `POST {cloud}/api/app/device/{device_id}/reminders`：电脑上的主助理或执行 Agent 替用户建提醒（设备令牌）。保留编号，用途说明改为「电脑调用，App 不调用」 | 待新增（提议） | 账号服务方案 6.4 |
| 93–94 | `PUT`／`DELETE {cloud}/api/app/push/devices/{installation_id}` | 待新增（提议） | 账号服务方案 6.5 |

原 04 第 3.5 节的 `register`（带 `verification_id`）、`email/verify`、`email/resend`、邮件链接 `token` 方式的 `reset` 与 `reset/validate`，以及 `/api/auth/password/change`、`/api/auth/logout`，**全部废弃**（审阅 C3、决定 D2、F9）。`POST {cloud}/api/auth/web-session`（`Account.kt:285-291`，`a1b9fcd`）只给网页登录用，App 不调用，列入 04 第 17 节。

**新增编号**

| # | 方法 | 路径 | 状态 | 用途 | 04 章节 |
|---:|---|---|---|---|---|
| 95 | POST | `/api/v1/tasks/{task_id}/thinking-level` | 已存在（main） | 运行中切换思考档位，下一轮生效 | 6.8 |
| 96 | DELETE | `/api/v1/assistants/projects/{pa_id}` | 待新增（提议），M3 | 删除项目助理（只删项目助理和关联关系，不删来源对话） | 10.3 |
| 97 | POST | `{cloud}/api/app/queue/blobs` | 待新增（提议） | 上传一份排队素材（multipart），返回 `blob_id`、`size_bytes`、`expires_at` | 19.4 |
| 98 | DELETE | `{cloud}/api/app/queue/blobs/{blob_id}` | 待新增（提议） | 删除未被任务引用的素材 | 19.4 |
| 99 | POST | `{cloud}/api/app/queue/tasks` | 待新增（提议） | 建排队任务 | 19.4 |
| 100 | GET | `{cloud}/api/app/queue/tasks` | 待新增（提议） | 排队任务列表 | 19.4 |
| 101 | GET | `{cloud}/api/app/queue/tasks/{task_id}` | 待新增（提议） | 排队任务详情（状态、阶段、进度、结果、错误、过期时间、时间线） | 19.4 |
| 102 | POST | `{cloud}/api/app/queue/tasks/{task_id}/cancel` | 待新增（提议） | 取消（幂等） | 19.4 |
| 103 | POST | `{cloud}/api/app/queue/tasks/{task_id}/retry` | 待新增（提议） | 重试失败的任务 | 19.4 |
| 104 | GET | `{cloud}/api/app/queue/usage` | 待新增（提议） | 排队空间用量：`used_bytes`、`limit_bytes`、`earliest_expiry_at`、`queued_count` | 19.4 |
| 105 | GET | `{cloud}/api/app/devices` | 待新增（提议） | 设备列表，每项加 `online`、`accepts_queue`、`last_queue_poll_at` | 19.2 |
| 106 | GET | `{cloud}/api/app/conversations?device=all` | 待新增（提议） | 并发读取各台在线电脑的对话列表并合并；离线电脑列在 `metadata.unavailable_devices`，不伪造 | 19.2 |
| 107 | GET | `{cloud}/api/app/connectors` | 待新增（提议） | 本账号已连接的连接器（GitHub 与 MCP 合并） | 13.6 |
| 108 | GET | `{cloud}/api/app/connectors/{connector_id}` | 待新增（提议） | 连接器详情 | 13.6 |
| 109 | DELETE | `{cloud}/api/app/connectors/{connector_id}` | 待新增（提议） | 断开连接器 | 13.6 |
| 110 | GET | `{cloud}/api/app/reminders` | 待新增（提议） | 还没触发的云端提醒，App 用来写本地闹钟兜底 | 14.5 |

#95 来源：`backend/flux/api/v1/tasks.py:973`（main `a1b9fcd`）／`:1022`（main `fae0571`）。

**修订后计数（04 第 2.1 节、07 第 0.1 节、06 AC-API-022／023 都按这里写）**

| 项 | 修订前 | 修订后 |
|---|---:|---:|
| App 调用的接口 | 94 | **110** |
| 已存在 | 55 | **63**（+#5–#11、+#95） |
| 待新增（提议） | 39 | **47**（−#5–#11；+#96–#110 中除 #95 外的 15 个） |
| 待新增：Flux 后端 | 19 | **20**（+#96） |
| 待新增：账号服务（新接口都在 `/api/app/*`，五段式信封） | 20 | **27**（#82–#94，共 13 个；#97–#110，共 14 个） |
| 已存在接口的字段扩展 | 13 组 | **13 组**（不变；设备的新字段在新接口 #105 里，不算扩展） |
| 路由 | 48 | **52**（+`me/queue`、`me/skills`、`me/skills/{skillId}`、`me/input`；一级 3 个，二级及以下 49 个） |

04 第 2.1 节按模块的计数改为：

| 模块 | 已存在 | 待新增（提议） | 章节 |
|---|---:|---:|---|
| 账号云：登录与会话 | 11 | 0 | 3 |
| 健康检查 | 1 | 0 | 4 |
| 执行 Agent 与模型 | 1 | 1 | 5 |
| 对话与消息 | 15 | 3 | 6 |
| 附件与文件下发 | 3 | 0 | 7 |
| 创作 | 10 | 2 | 8 |
| 素材整理与网页提取 | 0 | 3 | 9 |
| 助理空间 | 0 | 10 | 10 |
| 订阅账号 | 9 | 0 | 11 |
| 模型与密钥 | 5 | 0 | 12 |
| 连接器 | 8 | 7 | 13 |
| 提醒与通知 | 0 | 9 | 14 |
| 推送设备注册 | 0 | 2 | 15 |
| 账号服务：设备与对话聚合 | 0 | 2 | 19.2 |
| 账号服务：任务排队 | 0 | 8 | 19.4 |
| **合计** | **63** | **47** | |

改之前先核对：原表「对话与消息」应为已存在 14、待新增 3，「助理空间」应为 0／9，「连接器」应为 8／4，「提醒与通知」应为 0／8。若原表和这里推算的不一致，以「逐行数 04 第 2.2 节总表」的结果为准，并在交付说明里写出差异。

### 0.5 新增验收用例编号（06）

修订前 06 共 455 条（`rg -c '^- \[ \] \*\*AC-[A-Z0-9]+-[0-9]{3}\*\*' 规格/06_验收清单.md`）。本次新增 26 条，修订后 **481 条**。编号接着所在小节的号段往下写：

| 编号 | 优先级 | 06 小节 | 标题 |
|---|---|---|---|
| AC-G-053 | P0 | 1.5 | 能分发的包只用官方证书签名 |
| AC-CH-015 | P0 | 3 | 电脑不在线时，一级页显示提示条，排队任务有入口 |
| AC-TH-018 | P0 | 4.1 | 电脑不在线时发消息：如实显示「电脑不在线」，消息留在草稿，不排队，不显示已发出 |
| AC-EX-016 | P1 | 5 | DSH 按服务端是否启用来显示 |
| AC-EX-017 | P0 | 5 | 思考档位沿用 main 的接口和枚举 |
| AC-IN-016 | P1 | 6 | 大文本：不止一行才转文件，可以改回输入框，可以设为始终直接粘贴 |
| AC-VO-011 | P0 | 7 | 内置 Whisper 模型：首次使用不下载，断网可用，Android 8 起可用 |
| AC-AS-010 | P0 | 8.1 | 主助理和桌面是同一个；电脑不在线时助理消息留在草稿 |
| AC-ST-008 | P1 | 8.2 | 子任务需要的电脑不在线时，显示「等电脑开机」 |
| AC-PA-021 | P0 | 8.3 | 目标对话所在电脑不在线时，目标操作被阻止 |
| AC-PA-022 | P2 | 8.3 | 删除项目助理（M3，`features.project_assistant_delete`） |
| AC-CR-034 | P1 | 9（画布号段） | 原生画布与 #44 预览 HTML 对照 |
| AC-CR-050 | P0 | 9（新号段 050） | 电脑关机时：已缓存创作照常预览和轻量编辑（存本机）；新建生成进入排队 |
| AC-OR-009 | P0 | 10 | 电脑关机时素材整理进入排队，开机后完成并通知 |
| AC-BR-012 | P0 | 11 | 网页提取在手机本地完成，存成创作草稿，不依赖电脑 |
| AC-ME-005 | P0 | 12.1 | 排队任务页 `me/queue`：查看状态、取消、重试、空间用量 |
| AC-CON-018 | P0 | 12.3 | GitHub 账号级授权：App 不接触 `code`，一次授权所有电脑可用 |
| AC-NTF-012 | P0 | 12.5 | 电脑关机时，提醒照常按时提醒 |
| AC-NTF-013 | P0 | 12.5 | 没有推送（推送通道关闭或手机没有 GMS）时，未读和提醒靠拉取兜底 |
| AC-NTF-014 | P0 | 12.5 | 排队任务完成、失败、过期时发通知 |
| AC-API-047 | P1 | 14.3 | #105、#106：设备在线判定与 `device=all` 聚合，离线电脑不伪造 |
| AC-API-048 | P1 | 14.3 | #95 运行中切换思考档位 |
| AC-API-049 | P0 | 14.3 | 排队接口 #97–#104 契约（24 小时、每人 200 MB、单文件 50 MB、每任务 5 份、全站满 507） |
| AC-API-057 | P0 | 14.4 | 新中转透传 `Idempotency-Key`、`X-Request-Id`；电脑离线返回 503；直连失败改排队时沿用同一 `client_operation_id` |
| AC-API-058 | P0 | 14.4 | 账号服务新接口都在 `/api/app/*`，都是五段式信封 |
| AC-BAN-023 | P0 | 19.4 | 电脑不在线时不假装模型任务已完成；账号服务不调用模型 |

07 第 9 节分配表随之变化：第 1–13 节 286 → **306**（+20）；第 14 节 API 41 → **46**；第 19 节 BAN 21 → **22**；合计 455 → **481**。

### 0.6 工作包（07）

| 编号 | 名称 | 类型 | 里程碑 | 说明 |
|---|---|---|---|---|
| FE-21 | 技能管理 | 前端 | M2／M3 | 审阅 C8、决定 D3 |
| FE-22 | 手机审批 `decision` | 前端 | M3 之后 | 审阅第 1 节第 6 项：只做批准和拒绝 |
| FE-23 | 排队任务 | 前端 | M2 | 决定 E、F：`me/queue` 页、各处的排队入口、取消、重试、空间用量 |
| BE-10 | 排队任务领取与桌面配合 | 后端 | M1 起 | 账号服务方案第 8 节：`queue_worker.py`、上报能力、事件与提醒、连接器令牌、桌面开关 |
| CL-07 | 任务排队 | 账号服务 | M1 起 | 账号服务方案第 5 节：#97–#104 和电脑端领取接口 |
| CL-08 | 国内厂商推送通道评估 | 账号服务 | M2 | 审阅第 1 节第 7 项 |

修订后工作包共 **53 个**：FE 24、BE 10、CL 8、DS 1、QA 6、SR 4。

### 0.7 新增功能开关、错误码与字段（00、04、05、07 共用）

| 类型 | 名称 | 说明 |
|---|---|---|
| 功能开关 | `features.offline_queue` | #97–#104 就绪后打开。关闭时，电脑不在线只能如实提示「电脑不在线」，不提交，不假装完成 |
| 功能开关 | `features.account_connectors` | 账号级连接器就绪后打开；关闭时 GitHub 走设备级 #78–#81（过渡） |
| 功能开关 | `features.project_assistant_delete` | #96 就绪后打开（M3） |
| 功能开关 | `features.skill_management` | FE-21 与 BE-06 第二段就绪后打开 |
| 远程配置 | 不新增阈值 | 大文本过渡阈值 `large_text_threshold` 仍是 8000（审阅 C10：可以保留） |
| 账号偏好 | `large_text_mode` | `auto_file`（默认：超过阈值**且不止一行**才转文件）／`always_paste`（始终直接粘贴）；存在 05 第 10.2 节账号偏好里 |
| 错误码 | 503 `device_offline` | 中转发现目标电脑不在线（现有中转已返回 503；新中转沿用并写明 `code`） |
| 错误码 | 504 `device_timeout` | 请求已转发，60 秒内没有返回；写操作进入「待核对」 |
| 错误码 | 413 `queue_quota_exceeded` | 排队素材超过每人 200 MB；`data.used_bytes`、`data.limit_bytes` |
| 错误码 | 413 `file_too_large` | 单个文件超过 50 MB |
| 错误码 | 507 `queue_storage_full` | 全站排队空间已满或磁盘保护；提示「云端排队空间已满，请稍后或打开电脑处理」 |
| 错误码 | 410 `attachment_expired` | 素材已过期，任务还引用着它 |
| 错误码 | 409 `idempotency_conflict` | 同一 `client_operation_id` 再次提交时参数不同 |
| 字段 | #105 每项 `online`、`accepts_queue`、`last_queue_poll_at` | 「可以直连」= 存在 `online && accepts_queue` 的电脑（指定了电脑时就是那台） |
| 字段 | #54 `blocked_actions` 新增 `device_offline` | 目标对话所在电脑不在线 |
| 枚举 | 思考档位 | 沿用 main：`none`／`low`／`medium`／`high`（`backend/flux/core/agent_runtime/thinking.py:50-56`，main `a1b9fcd`），界面用中文标签，不显示英文值 |
| 枚举 | 排队任务状态 | `queued` 排队中、`claimed` 已领取、`running` 执行中、`succeeded` 完成、`failed` 失败、`cancelled` 已取消、`expired` 已过期 |
| 枚举 | 排队任务类型 | `organize`、`create_doc`、`create_page`、`create_design`（P5） |
| 通知类型 | `queue_done`、`queue_failed`、`queue_expired` | 04 第 14.1 节、第 15.2 节；`cancelled` 不通知 |

### 0.8 电脑离线承接设计（决定 B、C、E、F 落地，待新增（提议））

**H1 原则。** 首版没有云端 Agent，账号服务从不调用模型，也不解析、不预览素材内容。电脑关机时：不需要模型的功能在手机本地照常可用；四类生成任务进账号服务排队，开机后自动处理；对话和助理如实显示「电脑不在线」。界面任何地方都不能说「不需要电脑」或「已在云端完成」。

**H2 功能分类（账号服务方案第 7 节）。**

| 类别 | 功能 | 电脑关机时 |
|---|---|---|
| 不需要模型（手机本地） | 系统分享收素材、复制到私有目录、素材卡与预览；网页提取（P4，存成创作草稿）；已缓存创作的预览与轻量编辑（存本机编辑草稿，电脑在线后再保存）；本地提醒；通知列表（缓存加上次拉取的结果）；本地草稿；查看已缓存的对话历史 | 照常可用 |
| 不需要模型（账号服务） | 电脑建的提醒到点通知、通知中心、账号级连接器授权与管理 | 照常可用 |
| 可以排队（P5） | 素材整理（`organize`）；新建文档、交互页面、设计的生成（`create_doc`、`create_page`、`create_design`） | 进入排队，显示「电脑不在线，开机后自动处理」 |
| 不排队，如实提示 | 普通单聊发消息、主助理和项目助理对话 | 显示「电脑不在线」，消息留在草稿里，开机后由用户自己发送 |
| 需要电脑判断状态 | 项目助理的「接着干」「开副本」「先停止」；停止这一轮；切换执行 Agent 与模型；密钥连通性检查；订阅登录；审批 | 被阻止，原因 `device_offline`，提示「电脑开机后再试」 |

**H3 地址与中转。**
- `{cloud}` 是账号服务；新接口都在 `{cloud}/api/app/*`（决定 C）。
- `{base}` 改为 `{cloud}/api/app/devices/{device_id}/p`。中转规则见决定 C3；只能转发到本账号的电脑，否则 404；不记录请求和响应正文；超时 60 秒（`device_agent.py:20-21`）。

**H4 在线判定。** App 读 #105：`online` 表示中转 WebSocket 已连上，或 90 秒内有心跳（沿用现有判定；设备心跳 30 秒：`device_agent.py:40`、`145-155`）。「可以直连」= 存在 `online && accepts_queue` 的电脑，指定了电脑时就是那一台；否则可排队的任务走排队。直连时如果中转返回 503 或超时，可排队的任务自动改为排队，**沿用同一个 `client_operation_id`**，电脑那边按幂等处理，不会重复执行（账号服务方案 5.6、8.3）。

**H5 任务排队（CL-07，#97–#104，账号服务方案第 5 节）。**
- 建任务：先逐个上传素材（#97，每任务最多 5 份，单文件 50 MB），再 #99：`client_operation_id`、`kind`、`title`、`params`（≤ 16 KiB，不得含密钥）、`blob_ids`、`target_device_id?`（空表示任何一台接受排队的电脑，P6）。同一 `client_operation_id` 重复提交返回同一任务；参数不同返回 409 `idempotency_conflict`。
- 状态：`queued` → `claimed`（电脑领取，签租约）→ `running`（电脑开始执行）→ `succeeded`／`failed`；`queued`／`claimed` 到期变为 `expired`；租约超时或电脑主动交还（关机、退出登录）时回到 `queued`；`failed` 且可重试、素材没过期时，用户可以「重试」回到 `queued`。
- 取消（#102，幂等）：`queued` 直接取消；`claimed`／`running` 先标记，电脑下次心跳收到后停下并确认，才变成 `cancelled`；电脑一直不回应时，租约到期后变成 `cancelled`。执行中取消不保证电脑上没有产出，以电脑的确认说明为准。
- 期限：任务和素材都是创建后 24 小时过期（决定 C5）；结束后的记录保留 7 天（P3）；`running` 不因过期中断。
- 空间：每人 200 MB（任务完成或取消后立即释放）；全站 1 GB；满了返回 413 或 507，不静默丢任务（P1）。素材在账号服务上加密存放，不进日志。
- 结果：`result` 只有 `artifact_id`、`title`、`route`、`device_id`，不含正文。结果在电脑上：电脑在线时 App 经中转打开；电脑又离线时，打开页提示「电脑不在线，开机后可查看」。
- 通知：`succeeded` → `queue_done`，`failed` → `queue_failed`，`expired` → `queue_expired`（「电脑 24 小时内没有上线，任务已过期」）；`cancelled` 不通知（P2）。
- 电脑端（BE-10）：领取、下载素材、开始、心跳、完成、失败、交还、确认取消都用设备令牌，属于服务端之间的接口，不计入 App 接口数。每台电脑同时只处理 1 个任务。桌面设置里有开关「允许处理手机排队任务」，默认打开。
- 入队时界面要写清楚：「24 小时内开机才会处理」（账号服务方案第 12 节风险 2）。

**H6 通知与推送。** 通知条目一律在账号服务入库（CL-04），再按用户偏好交给推送（CL-05）。推送通道默认关闭，Firebase 项目由用户决定后再打开（F8）。**拉取兜底是必做的，而且在推送打开之前它就是主通道**：App 在前台时每 60 秒、WorkManager 每 15 分钟，拉 #88 未读数和 `#85?since=`；把 #110 返回的云端提醒写成本地闹钟；打开 App 时拉一次排队状态（#100）。国内厂商推送通道由 CL-08 评估。电脑上的事件经 `POST /api/app/device/{device_id}/events` 提交，按 `event_id` 幂等（服务端之间接口，不计数）。

**H7 重连。** 设备代理断线后指数退避重连（`device_agent.py:17`；上限 30 秒：`:41`）。电脑重连后立即拉一次排队任务（BE-10）。App 回到前台、下拉刷新、或拉到 `queue_*` 通知时，重新拉 #105 和 #100。

**H8 数据。**
- 对话：记录在电脑上；电脑 → 账号服务的对话备份沿用现有 `context_sync`（`backend/flux/cloud/context_sync.py:1-13`），App 首版不读备份。电脑不在线时，App 只显示本机缓存，并标明「电脑不在线，显示的是上次同步的内容」。
- 创作：生成结果在电脑上；手机上的预览和轻量编辑基于本机缓存（SQLCipher），编辑存成本机草稿，电脑在线后按 04 第 8.4 节 `base_version` 规则保存。
- 助理：主助理与桌面 Web 工作台的主助理是同一个实体（审阅 C11：main `apps/web-dashboard/src/pages/AssistantPage.tsx`），都在电脑上。

**H9 与账号服务方案不一致、需开发改方案的地方（写进 07 CL-03 与第 12 节）。**
1. 连接器授权回调：账号服务方案 6.3 写的是 App 调 `POST /api/app/connectors/{id}/oauth/callback`（App 拿着 `code`）。审阅 C9 的决定是「统一后端 HTTPS 回调，App 不接触 `code`」。规格按 C9 写（#84 改为查询授权结果），由 CL-03 改方案。
2. 其余部分（路径、状态、期限、空间、通知）规格都按账号服务方案写，没有分歧。

**H10 待确认（规格里标「待用户确认」或「待产品确认」，不影响写规格）。**
1. Firebase 项目和 FCM 凭据（用户，账号服务方案 U1）。
2. 账号服务方案整体仍是「待 @产品 确认」；确认时如果改了接口路径或数字，04 第 19 节要跟着改。

### 0.9 审阅点名的过时引用（原样照抄，逐条替换）

审阅「引用过时抽查」表（4a1804f → main `a1b9fcd`／#71 `78bd7c2`），原样照抄；最后一列是本次在 main `fae0571`（#71 已合入）上的核对值，替换时优先用它：

| 规格引用 | main 现状（审阅原文） | `fae0571` 核对值 | 规格中的位置 |
|---|---|---|---|
| `api/v1/__init__.py:40`（群聊下线注释） | 移到 `:44` | `:50` | 00:23（B3）；04:1749（第 17 节「群聊」行） |
| `tasks.py:777–786`（events 轮询） | `a1b9fcd:805`，#71 后为 `:840` | `:840` | 04:28；04:753（写作 `777-795`）；02:318 |
| `tasks.py:1190–1219`（cancel） | `a1b9fcd:1262`，#71 后为 `:1321` | `:1321` | 03:189；04:697 |
| `repository.py:185–239`（list_conversations） | `a1b9fcd:187`，#71 后为 `:193` | `:193` | 04:546；07:506（BE-01 第 2 项） |
| `schemas/api.py:93`（正文上限 8000） | `:95`（上限仍是 8000） | `:95` | 02:265；04:610；04:881 |
| `Account.kt:147–157`（OAuth start） | 约 `:322–332`；文件 +236 行，新增了注册和找回 | `:324-332` | 04:304；01:2261 |
| 00:450「没有思考参数」 | 已有（见 C6） | — | 00:450；07:530（BE-03 第 2 项） |
| 04:329「没有注册和找回接口」 | 已有（见 C3） | — | 04:329；03:1307 |
| `model_catalog.py`、`artifacts.py`、`designs.py`、`github.py`、`supervisor.py`、`mcp_connectors.py` | 没有变化，引用仍然有效 | — | 不改 |

审阅其他条目里点名、需一并替换的引用：

| 位置 | 旧写法 | 改为 |
|---|---|---|
| 04:1342（第 11.2 节来源） | `backend/flux/api/v1/claude_account.py:17-106` | `backend/flux/api/v1/claude_account.py:20-60`（文件只有 60 行；路由在 20、26、33、44、54 行） |
| 思考接口（C6） | 「参考仓库没有思考参数」 | `GET /api/v1/agent-runtime/thinking?runtime=&model=`（`api/v1/agent_runtime.py:14`）；`POST /api/v1/tasks/{id}/thinking-level`（`tasks.py:973`，`a1b9fcd`／`:1022`，`fae0571`）；`POST /tasks` 支持 `thinking_level`（`tasks.py:277–292`，`a1b9fcd`／约 `:305-326`，`fae0571`）；档位 `none / low / medium / high`（`core/agent_runtime/thinking.py:50–56`） |
| 签名（C5） | 只写 `debug`／`release` | main `apps/mobile-controller/app/build.gradle.kts:39–66` 找不到 keystore 时回落 AGP 默认 debug 签名（alias `androiddebugkey`），规格要求改为构建失败（见 07 FE-00、FE-20） |
| 注册找回（C3） | 04:338–344 的另一套接口 | 第 0.4 节 #5–#9 |

其余引用不在本次刷新范围，等 BE 包开工时按合入后的 main 统一刷新（审阅建议）。

---

### 0.10 开发草稿中已裁定的工程事项（随草稿并入 07 第 5 节，各文件同步）

`规格/07-第5节-前端工程约定-草稿.md` 第 5.11 节「已裁定（2026-12-02，@产品）」记录了下列事项。本简报照此执行；它们与第 0.3 节不冲突：

| 事项 | 裁定 | 需同步的文件 |
|---|---|---|
| 依赖注入 | Hilt（KSP） | 07 |
| 宋体 | 打包 Noto Serif SC 子集，不用 Google 可下载字体（审阅 C14 字体项由此解决） | 01 第 2 节、05、07、06 |
| 语音模型 | Whisper `ggml-base-q5_1`（约 57 MB）随包；release 只出 `arm64-v8a`；**APK ≤ 150 MB**，CI 超限即失败（体积硬上限，不属于「只跟踪」的性能阈值） | 05 第 6 节、07 FE-09／FE-20、06 AC-PERF-040、AC-VO-011 |
| 技能管理 | FE-21，模块 `:feature:skills`，路由 `me/skills`、`me/skills/{skillId}` | 00、01、07 |
| 粘贴与语音偏好 | 新页面 `me/input`「输入与语音」（放「始终直接粘贴」与语音设置） | 00 第 4 节、01、02、06 AC-IN-016 |
| 版本口径 | 以 main 的 0.9.20／versionCode 1005 为准，重做期间不改 | 07 FE-00／FE-20 |
| 包归属执行 | `owner-ok:<包号>` 标签 + CI 检查 + SR-03 审查 | 07 |
| 签名 | 只用官方证书，指纹 SHA-256 `ec560d8d7ae3a15cc06c876a339e8e7e6190d37aca744e105a839710ba470c05` | 07、06 AC-G-053 |
| 令牌文件 | `规范/设计令牌.json` | 全部 |
| 注册／找回 | 验证码流程；`auth/verify-email`、`auth/reset` 参数改为邮箱 + 验证码；删除邮件链接深链 | 00、01、02、03、04、05 |

草稿第 5.11 节「仍待拍板」前两项已由决定 B、C、E、F 答复，第 3 项仍待产品与验收确认（见本简报第 3.7 节）。
## 1. 文件 04_接口规范.md

本节可以单独执行：账号服务承接（第 0.8 节）的接口定义都落在 04。改完后，04 的数字必须和第 0.4 节一致。账号服务的接口细节以账号服务方案（`账号服务改动方案-草稿.md`）为准，04 里写到 App 实现需要的程度，并注明「详见账号服务方案第 n 节」。

### 1.1 头部与第 1 节通用约定

1. 头部「参考代码」段（04:5）后面加一句：「本次修订（2026-12-02）新增或刷新的 main 引用，在行内注明提交（`a1b9fcd` 或 `fae0571`）；没注明的仍指 `4a1804f`。账号服务的实现方案见 `账号服务改动方案-草稿.md`。」
2. **1.1 地址表**（04:19–26）：
   - `{cloud}` 行：保留「独立的私有服务，不在参考仓库中」这个事实，删掉任何暗示「不能改」的话。补一句：「用户已同意按本规格改账号服务（2026-12-02），代码在私有仓库 `qiuli55/flux-cloud`。新增的 App 专属接口在 `{cloud}/api/app/*`，统一用五段式信封（1.3）；账号身份接口仍在 `{cloud}/api/auth/*`，格式不变。」
   - `{base}` 行改为：「账号模式 `{cloud}/api/app/devices/{device_id}/p`（新中转，**待新增（提议）**）；旧中转 `{cloud}/api/devices/{device_id}/p` 已存在（`app/data/Account.kt:44-46`），只留给旧版 App。」
   - 「判断是否中转」行改为：地址里含 `/api/app/devices/` 或 `/api/devices/`。
3. 04:28 中转说明：引用改为 `backend/flux/api/v1/tasks.py:840`（main `fae0571`）。再补一段「新中转规则（待新增（提议），账号服务方案 6.2）」：
   - 透传 `Idempotency-Key`、`X-Request-Id`；`X-Request-Id` 缺省时由服务端生成，并在响应头带回；回传 `Retry-After`。
   - 不透传 App 的 `Authorization`：账号服务校验用户令牌，设备代理用本机令牌访问本机 Flux（`scripts/device_agent.py:12`、`188-190`）。现有设备代理只转发三个请求头（`device_agent.py:42`、`90-94`），要同步放开。
   - 只能转发到本账号的电脑，否则 404。不记录请求和响应正文。
   - 目标电脑离线时返回 503 `device_offline`。已转发但 60 秒内没有返回时，返回 504 `device_timeout`（`device_agent.py:20-21`）。
4. **1.2 请求格式**：新增请求头那一行补「经中转时由账号服务原样透传」。
5. **1.4 鉴权**表「收到 401」行（04:87）改为：「强制续期一次。**只有发送消息在续期后带幂等键（`client_message_id`、`Idempotency-Key`）重发一次**；其他写请求不自动重发，按 03 第 4 节进入『待核对』。续期失败进入『已过期』（03 第 18 节）。」（决定 D1，审阅第 1 节第 11 项）
6. **1.4「多用户隔离」段**（04:91）末尾补：「账号服务的新接口和新中转都按账号隔离；别的账号的资源一律返回 404，不暴露是否存在。电脑调用账号服务时用**按账号隔离的设备令牌**，路径里的 `device_id` 必须和令牌对应（沿用现有 `device_token`：`device_agent.py:15-16`、`75-83`；`backend/flux/cloud/memory_sync.py:39-44`）。」
7. **1.5 错误码表**加这些行，App 的处理分别写：
   | 状态 | `code` | App 处理 |
   |---|---|---|
   | 503 | `device_offline` | 按 02 第 7.6 节「电脑不在线」处理；可以排队的任务改为排队（19.4），沿用同一个 `client_operation_id` |
   | 504 | `device_timeout` | 写操作进入「待核对」 |
   | 413 | `queue_quota_exceeded` | 提示「排队素材已满（200 MB），请等已排队的任务处理完，或取消一部分」 |
   | 413 | `file_too_large` | 提示「单个文件不能超过 50 MB」 |
   | 507 | `queue_storage_full` | 提示「云端排队空间已满，请稍后或打开电脑处理」；素材和任务留在本机，不丢 |
   | 410 | `attachment_expired` | 提示「素材已超过 24 小时，请重新选择」 |
   | 409 | `idempotency_conflict` | 不重试；记录日志，提示「这个任务已经提交过」 |

### 1.2 第 2 节接口清单与计数

1. **2.1 计数表**整张换成第 0.4 节「04 第 2.1 节按模块的计数」表（63／47）。计数口径段补一句：「电脑调用账号服务的接口（领取排队任务、下载素材、上报事件、上报能力、取连接器令牌）和服务方 OAuth 回调，不是 App 调用的，不计数，见第 19 节和账号服务方案。#91 是电脑调用的，为了不改号保留在总表里。」
2. 2.1 下方「字段扩展」段保持 13 组。
3. **2.2 总表**：
   - #5–#11 按第 0.4 节改路径、改状态为「已存在」：#5–#9 写「main 客户端调用」，#10、#11 写「账号服务已有，App 首次调用」。用途分别改为「发送注册验证码」「验证码注册并登录」「邮件服务状态」「发送重置验证码」「验证码重置密码」「修改密码」「注销当前 refresh token」。
   - #82–#94 改为第 0.4 节的 `/api/app/...` 路径。#84 用途改为「查询本次授权的结果」；#91 用途改为「电脑替用户建提醒（App 不调用）」。
   - 追加 #95–#110 共 16 行（第 0.4 节「新增编号」表）。
   - 表格加一列「承接方」：`账号服务`（#1–#11、#82–#94、#97–#110）；`对话所在电脑`（其余）。
   - 04:256 关于 #91 的说明改成和上面一致。

### 1.3 第 3 节账号云：登录与会话

1. 04:262 开头段：保留「源码不在参考仓库中」，补「main 客户端已经在调用注册、找回、邮件状态接口（`Account.kt:237-291`，main `a1b9fcd`）；改密码、注销接口账号服务已有（账号服务方案 6.1）」。
2. 3.2（04:304）整段改为：「首版登录页不放『使用 GitHub 登录』（审阅第 1 节第 2 项，已裁定）。保留 `flux://auth` 深链解析和这个接口，以后需要时再用；GitHub 只在『连接器』里授权。OAuth 发起地址见 `Account.kt:324-332`（main `fae0571`）。」
3. 3.4（04:312–325）末尾补：「新 App 改用 #105 `GET /api/app/devices`（19.2），它在本接口的基础上多返回 `online`、`accepts_queue`、`last_queue_poll_at`。#4 保留给旧版 App 和过渡期。」
4. **3.5 整节重写**，标题改为「3.5 注册、邮件状态、找回密码、修改密码（已存在）」：
   - 删除「参考仓库与参考 App 都没有这些流程的接口」（04:329），以及 04:338–346 的旧接口表和 `reset/validate` 说明。
   - 新表（字段以 main 客户端为准，`git -C /workspace/flux show a1b9fcd:apps/mobile-controller/app/src/main/java/top/qiuli55/flux/mobile/data/Account.kt` 第 225–300 行）：
     | # | 接口 | 鉴权 | 请求 | 成功 | 说明 |
     |---|---|---|---|---|---|
     | 7 | `GET /api/auth/mail-status` | 无 | — | `{"enabled": bool}` | `false` 时注册不需要验证码 |
     | 5 | `POST /api/auth/register/send-code` | 无 | `email` | 无业务数据 | 重发也调用它 |
     | 6 | `POST /api/auth/register/token` | 无 | `email`、`username`、`password`、`code`（`enabled=false` 时省略） | 同 3.1 的会话 | 注册成功就登录 |
     | 8 | `POST /api/auth/password/forgot` | 无 | `email` | 无业务数据 | 已注册和未注册的邮箱响应相同 |
     | 9 | `POST /api/auth/password/reset` | 无 | `email`、`code`、`new_password` | 成功 | 成功后回登录页 |
     | 10 | `POST /api/auth/password` | Bearer | 当前密码、新密码；可带 `refresh_token` | 成功 | 带 `refresh_token` 时只踢掉其他端，本机会话保留；字段名以 CL-01 的 OpenAPI 为准 |
   - 保留三条统一规则（不透露邮箱是否已注册；频率限制 429 + `Retry-After`；密码规则、验证码位数、冷却时间以服务端为准，App 不内置）。补：#1–#11 都不是五段式信封，按 main 客户端的方式解析（同 3.1）；错误码的具体取值由 CL-01 写进 OpenAPI 后回填。
   - 补一句：「不做邮件链接，不做 App Links，不需要 `/.well-known/assetlinks.json`（决定 D2，审阅第 1 节第 13 项）。」
5. 3.6（04:350）路径改为 `POST {cloud}/api/auth/logout/token`，状态改为「已存在」，响应按账号服务现有格式（CL-01 确认后回填）。

### 1.4 第 5 节执行 Agent 与模型（DSH、思考档位）

1. 04:422 `dsh` 行改为：「已存在。执行 Agent 列表以服务端返回为准：服务端启用 DSH 时显示（排在五个之后），没启用时不显示。五个产品执行 Agent 始终显示，没接入的显示不可用。」（审阅 C7）
2. 04:424「缺口」行：删掉「没有思考能力」，改为「思考能力 main 已有（见 5.3），目录只做聚合」。
3. **5.2 `/execution/catalog`**：`models[].thinking` 沿用 main。`thinking.levels` 只取 `none`／`low`／`medium`／`high`（`core/agent_runtime/thinking.py:50-56`，`a1b9fcd`），能力来自 `GET /api/v1/agent-runtime/thinking?runtime=&model=`（`api/v1/agent_runtime.py:14`，`a1b9fcd`）；`/execution/catalog` 只聚合，不另起枚举。删除 `toggle` 类型（或写明 `toggle` 对应 `none`／`high` 两档，以 main 中 DSH 的说明为准）。示例（04:453、464）跟着改。`label` 用中文「不思考」「低」「中」「高」，界面不显示英文值。
4. 新增 **5.3 思考档位（已存在，main）**：列出 `GET /agent-runtime/thinking`（App 不直接调用，由 #14 聚合，列入第 17 节）；#95 `POST /tasks/{id}/thinking-level`（`tasks.py:973`，`a1b9fcd`／`:1022`，`fae0571`；下一轮生效）；`POST /tasks` 的 `thinking_level`（`tasks.py:277-292`，`a1b9fcd`）。

### 1.5 第 6 节对话与消息

1. 6.1 投影里的 `execution` 示例（04:525、798、1170）：`thinking` 的值改用 main 的枚举。
2. 6.2（04:546）引用改为 `repository.py:193`（main `fae0571`）。04:549 `device=all` 行改为：「由账号服务 #106 `GET /api/app/conversations?device=all` 聚合（19.2）：并发读各台在线电脑，离线电脑列在 `metadata.unavailable_devices`，不伪造。#106 就绪前只显示当前电脑的对话。」
3. 6.3（04:588）：`execution.thinking` 改用 main 的 `thinking_level` 字段。
4. 6.5（04:610）引用改为 `schemas/api.py:95`（main `a1b9fcd`），上限仍是 8000；（04:645）第 3 项 `execution` 的思考字段同上。
5. 6.5 末尾补「电脑不在线时」：发送前 #105 显示电脑不在线，或请求返回 503 `device_offline` 时，**不发送、不排队**（P5）。消息留在输入框草稿，界面显示「电脑不在线」（02 第 7.6 节）。不得显示「已发出」。
6. 6.7（04:697）引用改为 `tasks.py:1321`（main `fae0571`）。电脑不在线时「停止这一轮」不可用（`device_offline`）。
7. 6.8 加 #95 一行（第 0.4 节）。
8. 6.10（04:753）`tasks.py:777-795` 改为 `tasks.py:840`（main `fae0571`）开始的同一个处理函数。

### 1.6 第 7 节附件

7.1 末尾补：「排队任务的素材不走 #32，走 #97（19.4）：每任务最多 5 份，单个 50 MB，保留 24 小时，每人共 200 MB。」04:881 引用改为 `schemas/api.py:95`（main `a1b9fcd`）。

### 1.7 第 8 节创作

1. 第 8 节开头补「电脑不在线时」：已缓存的创作照常预览；轻量编辑存成本机编辑草稿（05 第 3.11 节），电脑在线后按 8.4 的 `base_version` 规则保存，冲突时按原规则处理。新建文档、交互页面、设计需要生成的，电脑不在线时进入排队（`create_doc`、`create_page`、`create_design`，19.4），完成后结果在电脑上。
2. 8.9（04:1045–1050）补：「**#44 返回的预览 HTML 是原生画布渲染的一致性基准**（审阅 C12）。App 用原生方式重绘 DesignSpec JSON，渲染器必须通过和 #44 预览的对照测试（AC-CR-034）。轻量编辑只改所选节点的 `text`、颜色、`x`、`y`，这一点不变。」

### 1.8 第 9 节素材整理与网页提取

1. 9.1 开头补：「素材整理需要模型，只在电脑上的 Flux 后端执行。存在可以直连的电脑（19.2）时经中转调 #47、#48，和原来一样。没有时，界面显示『电脑不在线，开机后自动处理』；用户确认后，素材逐个上传到 #97，再建 `kind=organize` 的排队任务（#99），进入排队状态页；电脑开机后自动领取执行，完成时发通知（19.4）。直连失败（503 或超时）时改为排队，沿用同一个 `client_operation_id`。」删除任何「不要求电脑在线」的说法。
2. 9.2 开头补：「首版网页提取在手机本地完成（P4）：清洗 HTML，转成 Markdown 或单文件 HTML，直接存成创作草稿，不排队，也不依赖电脑。#49 首版不调用，接口定义保留，留给以后。」

### 1.9 第 10 节助理空间

1. **10.0 表**加一行（审阅 C11）：「main 的 Web 工作台已经有『主助理』页 `apps/web-dashboard/src/pages/AssistantPage.tsx`（main `a1b9fcd`），直接调 Supervisor 接口。#50 返回的主助理必须和桌面工作台的主助理是**同一个实体**，不能两边各有一个。」
2. 10.0 末尾补：「助理空间接口由电脑上的 Flux 后端提供。电脑不在线时，列表和历史只读本机缓存；发给助理的消息不排队，留在草稿里，界面显示『电脑不在线』（P5）。」
3. **10.3 项目助理**加 #96 `DELETE /api/v1/assistants/projects/{pa_id}`（待新增（提议），M3，审阅第 1 节第 5 项）：只删项目助理和关联关系，不删来源对话；幂等，已删除的返回 404；功能开关 `features.project_assistant_delete`。
4. **10.4** `blocked_actions` 的枚举加 `device_offline`：目标对话所在电脑不在线时，「接着干」「开副本」「先停止」都被阻止，「读历史」仍可用（读缓存）。
5. **10.6 技能**末尾加「技能管理（M2／M3，FE-21）」：手机上要能管理技能（审阅 C8，决定 D3）。管理接口（查看、启用或停用、移除）由 BE-06 第二段提交 OpenAPI 后再编号、进总表，本版不计数。可参考现有能力：`GET /api/v1/capabilities`、`POST /capabilities/scan`、`POST /capabilities/import`（`backend/flux/api/v1/capabilities.py:20-46`，main `fae0571`）。

### 1.10 第 11 节订阅账号

04:1342 的来源改为 `backend/flux/api/v1/claude_account.py:20-60`（文件共 60 行）。

### 1.11 第 13 节连接器

1. 13.5（04:1508–1540）「缺口」段改写成定案：「GitHub 授权按 Flux 账号由账号服务加密托管，一次授权，所有电脑都能用。首版要求用户在『连接器』里重新授权一次，不迁移电脑上已有的令牌（账号服务方案 6.3）。服务方回调走账号服务的 HTTPS 地址，App 只用 Custom Tabs 打开授权页、接收结果，**不接触 `code`**（审阅 C9）。设备级 #78–#81 只在 `features.account_connectors` 关闭时过渡使用；`flux://github-link` 回跳只在过渡期使用。」
2. 13.6 的路径全部改为 `/api/app/connectors/...`（第 0.4 节），写明这样可以避开账号服务已有的 `DELETE /api/connectors/github`。内容：
   - #82 目录条目带 `available`、`status`、`unavailable_reason`。
   - #83 返回 `attempt_id`、`authorize_url`；`state` 一次性，10 分钟过期。
   - 回跳 `flux://connector-link?connector={id}&attempt={attempt_id}`，不带 `code`、`state`。App 只在内存保存 `attempt_id` 并比对，再调 #84 取结果（`pending`／`connected`／`denied`／`expired`／`failed`）。
   - #107 列表（GitHub 和 MCP 合并）、#108 详情、#109 断开。
   - 授权失效时，账号服务生成 `connector_reauth` 通知。
   - 电脑取令牌用设备令牌调 `GET /api/app/device/{device_id}/connectors/{id}/token`（服务端之间，不计数）。
   - 所有响应都是五段式信封。
   - 加一行「与账号服务方案的差异」：账号服务方案 6.3 写的是 App 调 `POST …/oauth/callback`；本规格按审阅 C9 改为服务端回调加 #84 查询，由 CL-03 改方案（第 0.8 节 H9）。

### 1.12 第 14 节提醒与通知、第 15 节推送

1. 14 节开头（04:1570）改写：「本节接口由账号服务提供（账号服务方案 6.4），路径全部是 `/api/app/...`，响应用五段式信封（逐条核对示例）。提醒和通知不需要模型，电脑关机时照常送达。通知保留 30 天（P3）。」并说明（审阅 C13）：「自动化（#70，桌面端的定时与触发执行，`/api/v1/automations`）不是 App 的提醒；App 不展示自动化。自动化需要提醒用户时，由电脑经 `POST /api/app/device/{device_id}/events` 提交事件，生成普通通知条目。」
2. 14.1 通知类型加 `queue_done`、`queue_failed`、`queue_expired`（`target.route` 指向结果，例如 `artifact/{artifact_id}`；电脑不在线时打开页提示「电脑不在线，开机后可查看」）和 `connector_reauth`；写明 `cancelled` 不通知，电脑在线直连完成的任务不通知（P2）。#85 参数加 `since`。
3. 14.5：#91 改为电脑调用（设备令牌），「已设置提醒」的系统消息由电脑自己写进对话；加 #110 `GET /api/app/reminders`（还没触发的云端提醒，App 用来写本地闹钟兜底）；账号服务每 30 秒扫描一次到点的提醒，重启后补发错过的提醒并注明延迟。用户在手机上自己建的提醒完全在本机，不经过账号服务。
4. 15 节开头（04:1638）改写：「推送通道走账号服务的 provider 抽象（`none`／`fcm`），**Firebase 项目定下来之前是 `none`**（待用户确认，账号服务方案 U1）：通知照常入库，App 靠拉取得知。拉取兜底是必做的：App 在前台时每 60 秒、WorkManager 每 15 分钟，拉 #88 和 `#85?since=`；把 #110 写成本地闹钟；打开 App 时拉一次排队状态 #100。国内厂商推送由 CL-08 评估，接口和负载不变。」路径改为 `/api/app/push/devices/{installation_id}`；注册记录绑定会话，退出登录、改密码踢掉会话、注销账号后不再推送。
5. 15.2 负载 `type` 加 `queue_done`、`queue_failed`、`queue_expired`；只发 data message，`title` ≤ 40 字、`body` ≤ 80 字，不含消息原文、密钥和邮箱。

### 1.13 第 16、17、18 节

1. **16 节字段扩展表**保持 13 组；`execution.thinking` 一行改为沿用 main 的枚举。
2. **17 节「App 不调用」表**加这些行（审阅 C13；来源用 main `fae0571`）：
   - 自动化 `/api/v1/automations*`（`backend/flux/api/v1/automations.py:14`）：桌面端的定时与触发执行；和提醒的关系见第 14 节。
   - 文件库 `/api/v1/file-library*`（`backend/flux/api/v1/file_library.py:15`）：桌面端文件管理。
   - Agent 能力 `/api/v1/agent-capabilities*`（`backend/flux/api/v1/agent_capabilities.py:12`）：桌面端能力配置；手机上的技能管理走 FE-21 的接口。
   - 桌面控制 `/api/v1/desktop/*`（`backend/flux/api/v1/desktop.py:20`；只允许桌面端调用：`desktop.py:3-4`）。
   - 思考能力查询 `GET /api/v1/agent-runtime/thinking`（`agent_runtime.py:14`）：由 #14 聚合。
   - 网页登录 `POST {cloud}/api/auth/web-session`（`Account.kt:285-291`，`a1b9fcd`）。
   - 电脑调用的账号服务接口 `/api/app/device/{device_id}/*`（领取排队任务、素材下载、事件、能力上报、连接器令牌）：见第 19 节。
   - #49 网页提取：首版不调用（P4）。
   - 「群聊」行的引用改为 `backend/flux/api/v1/__init__.py:44`（`a1b9fcd`）／`:50`（`fae0571`）。
   - 「执行决策与审批」行补：M3 之后 FE-22 只接 `decision` 的批准和拒绝，立项时把对应接口移进总表并计数；`secure_input` 永远不上手机。
3. **18.1／18.2** 补「账号服务新接口必须在 `/api/app/*`、用五段式信封，由 QA-02 核对（AC-API-058）」；18.3 联调补「电脑关机场景：排队、电脑开机后领取、完成通知」。

### 1.14 新增第 19 节「账号服务：电脑离线承接（待新增（提议））」

放在第 18 节之后，已有节号不重排。按第 0.8 节写全，接口细节写「详见账号服务方案第 n 节」。至少包括：

- **19.1 原则**：照抄第 0.8 节 H1、H2 两段（H2 的表照搬）。
- **19.2 设备与对话聚合（#105、#106）**：
  - #105 每项字段：`device_id`、`name`、`platform`、`online`、`accepts_queue`、`last_queue_poll_at`、`last_seen_at`。
  - 在线与「可以直连」的判定照抄 H4。
  - #106 参数 `device=all`、`limit`、`page_token`；合并规则、`metadata.unavailable_devices`。
  - 新中转规则（第 1.1 节第 3 条）。
- **19.3 电脑端接口（不计数）**：列出 `PUT /api/app/device/{device_id}/profile`（上报 `accepts_queue`、`queue_kinds`、版本）、排队领取的整套接口（`pending`、`claim`、素材下载、`start`、`heartbeat`、`complete`、`fail`、`release`、`cancel-ack`）、`events`、`reminders`（#91）、连接器令牌。写明：设备令牌，`device_id` 必须和令牌对应；租约相关接口另带 `X-Flux-Lease`。细节见账号服务方案 5.4、6.2–6.4。
- **19.4 任务排队（#97–#104）**：照抄 H5。字段表：
  - #97：multipart 一份文件；响应 `blob_id`、`size_bytes`、`expires_at`。
  - #98：只能删除没被任务引用的素材。
  - #99 请求：`client_operation_id`（必填，幂等）、`kind`（四种之一）、`title`（≤ 120 字）、`params`（≤ 16 KiB，不得含密钥）、`blob_ids`（≤ 5）、`target_device_id`（可空）；请求头可带 `Idempotency-Key`。重复提交返回同一任务（200）；参数不同 409。
  - #100：参数 `status`（可多选）、`limit`、`page_token`。
  - #101：`task_id`、`kind`、`title`、`status`、`stage`、`progress`、`target_device_id`、`created_at`、`expires_at`、`result`（`artifact_id`、`title`、`route`、`device_id`）、`error`（`code`、`message`）、`timeline`。
  - #102：幂等；结束状态时返回当前状态，不报错；`claimed`／`running` 时返回带 `cancel_requested=true` 的当前状态。
  - #103：只对 `failed`、可重试、素材没过期、没用完重试次数（默认 3 次）的任务有效。
  - #104：`used_bytes`、`limit_bytes`、`earliest_expiry_at`、`queued_count`。
  - 状态表：七个状态的英文值、中文、能做的操作（第 0.7 节枚举；03 第 23 节）。
  - 单独一行加粗：**账号服务不解析、不执行任务内容，不调用模型。**
- **19.5 通知、推送与重连**：照抄 H6、H7。
- **19.6 数据**：照抄 H8。
- **19.7 与账号服务方案的差异、待确认**：照抄 H9、H10。

### 1.15 04 自查

- `rg -n "/api/connectors|/api/notifications|/api/push|/api/reminders|password/change|/api/auth/logout\b|email/verify|verification_id"`：新接口都改成了 `/api/app/...`，废弃的接口不再出现（第 3.5 节「为什么不做」的说明除外）。
- 第 2.1 节合计 63／47，第 2.2 节共 110 行；第 16 节 13 组。
- `rg -n "assetlinks|App Links|邮件链接|reset/validate"` 只剩「不做」的说明。
- `rg -n "不要求电脑|闭环|电脑关机|常驻创作库"`：不再有「电脑关机时也能完成需要模型的任务」之类的说法。

---
## 2. 文件 05_数据模型与本地存储.md

本节可以单独执行：电脑离线时手机要存什么、怎么同步，都写在这里。

### 2.1 第 1、2 节存储分层与模型

1. 第 1 节存储分层表加一行「排队任务」：Room 表 `queue_tasks`（见 2.2），当前账号；整库已经用 SQLCipher，不另做字段加密。再加一行「待排队的素材」：私有目录 `queue_staging/`，排队提交成功或取消后删除。
2. 2.2 账号与设备：`Device` 加 `online`、`acceptsQueue`、`lastQueuePollAt`（来自 04 #105）；派生 `canDirect` =「存在 `online && acceptsQueue` 的电脑；指定了电脑时就是那台」（04 第 19.2 节）。
3. 2.3 执行设置：思考档位改用 main 的枚举 `ThinkingLevel { NONE, LOW, MEDIUM, HIGH }`（`backend/flux/core/agent_runtime/thinking.py:50-56`，main `a1b9fcd`），界面的中文标签由字符串资源给出，不显示英文值。Agent 列表不写死：五个产品执行 Agent 固定显示，服务端启用 DSH 时再追加（审阅 C7）。
4. 2.5 消息：`MessageSendState` 加 `BLOCKED_DEVICE_OFFLINE`（电脑不在线，没发出，正文退回输入框草稿）。**不加**排队相关状态：对话消息不排队（P5）。
5. 2.7 助理空间：项目助理加 `deletable`（`features.project_assistant_delete` 打开时为 true）。
6. 新增 **2.12 排队任务** `QueueTask`：`taskId`、`clientOperationId`、`kind`（`ORGANIZE`／`CREATE_DOC`／`CREATE_PAGE`／`CREATE_DESIGN`／`Unknown(raw)`）、`title`、`status`（`QUEUED`／`CLAIMED`／`RUNNING`／`SUCCEEDED`／`FAILED`／`CANCELLED`／`EXPIRED`／`Unknown(raw)`）、`stage`、`progress`、`targetDeviceId`、`createdAt`、`expiresAt`、`result`（`artifactId`、`title`、`route`、`deviceId`）、`error`（`code`、`message`、`retryable`）、`cancelRequested`、`localRef`（关联本机整理页或创作草稿）。字段对应 04 第 19.4 节。
7. 新增 **2.13 排队空间** `QueueUsage`：`usedBytes`、`limitBytes`、`earliestExpiryAt`、`queuedCount`（04 #104）。

### 2.2 第 3 节本地数据库

1. 3.2 表总览加一行 `queue_tasks`（上限 200 行；结束状态的保留 7 天后删除，和服务端 P3 一致）。
2. 新增 **3.16 `queue_tasks`**：列同 2.12，主键 `client_operation_id`（提交成功前还没有 `task_id`），唯一索引 `task_id`，索引 `(status, created_at)`。本机专用状态 `LOCAL_PENDING`：素材上传中或建任务请求还没确认。提交超时时用同一个 `client_operation_id` 重试（服务端幂等）。上传或建任务返回 507、413 时，行保留为 `LOCAL_PENDING` 并记下错误，素材留在 `queue_staging/`，等电脑在线直连或空间释放后再提交，**不静默丢弃**（P1）。
3. 3.7 `pending_operations`：补一句「它只处理**手机没网**；**电脑不在线**时可以排队的任务交给排队（3.16），对话消息退回草稿，两者不混用」。
4. 迁移编号由 FE-04 依次申请（与 07 第 5.5.3 节一致）。

### 2.3 第 4 节缓存与离线

1. 4.6 离线判定拆成两种，并写清区别：
   - **手机没网**（原规则不变）：读本地；写操作只允许草稿，以及发送消息进入 `pending_operations`。
   - **电脑不在线**（#105 没有可以直连的电脑，或请求返回 503 `device_offline`）：
     - 读本地缓存，界面标明「电脑不在线，显示的是上次同步的内容」。
     - 已缓存的创作照常预览；轻量编辑存成 `edit_drafts`，电脑在线后保存。
     - 可以排队的四类任务交给排队（`features.offline_queue` 打开时）。
     - 对话消息和助理消息不发送，正文退回输入框草稿。
     - 需要电脑判断状态的操作（停止、接着干、开副本、切换执行设置、密钥检查、订阅登录、审批）直接禁用并说明。
   - 两种同时发生（手机没网，电脑也不在线）：只按「手机没网」显示；网络恢复后再判断电脑。
2. 4.7 多设备：补「判断能不能直连用 #105；排队任务默认任何一台接受排队的电脑都能领，手机可以在提交时指定某一台（P6）」。
3. 新增 **4.8 网页提取的本地保存**（P4）：提取结果（清洗后的 HTML、Markdown 或单文件 HTML）直接存成本机创作草稿；电脑在线后经 #36 保存到电脑，之后按普通创作处理。

### 2.4 第 5 节敏感数据

5.1 敏感数据清单：删除「重置密码 `token`（邮件链接）」一行（05:789），改为「注册和重置用的验证码、注册时暂存的密码｜只放内存｜提交成功或离开流程就丢弃；注册两步之间，密码只放在 ViewModel 内存里，不写 `SavedStateHandle`，不落盘」。账号级连接器授权的 `attempt_id` 也只放内存。

### 2.5 第 6 节端侧语音转文字（审阅 C4，必改）

1. 6.1 引擎选择整表改写：
   - 主路径：**内置 whisper.cpp 和 Whisper 模型，直接打进安装包**（MIT 许可）。首次使用不下载，断网可用，Android 8（API 26）起可用，不上传音频。
   - 加速路径（可选）：API 31 及以上、系统端侧识别可用时，可以用 `createOnDeviceSpeechRecognizer` 实时显示未定稿的文字；系统路径不可用或出错时回到内置模型，不进入「不可用」。
   - 仍然**不**用 `createSpeechRecognizer`（联网识别）和任何云端识别。
2. 删除 05:838「不在 App 内打包离线语音模型（规格决定…）」整句，改为（第 0.10 节已裁定）：「模型用 whisper.cpp + `ggml-base-q5_1`（约 57 MB），放在 `src/main/assets/whisper/`（`noCompress`），通过 JNI 调用；release 只出 `arm64-v8a`；APK 不超过 150 MB（FE-20 在 CI 里检查，超了就失败）。开源许可写进许可页。」
3. 6.2 识别参数：补内置模型的参数（16 kHz 单声道 PCM，只在内存缓冲；60 秒上限；语言 `zh`；转写在后台线程；取消就释放缓冲）。录音时的「未定稿文字」：系统加速路径可用时实时显示；只用内置模型时显示计时和「正在转写」，停止后写入文字。
4. 6.3、6.4 保留；6.4 补「模型文件随包，加载前校验哈希；损坏时进入不可用，提示重新安装」。
5. 05:872「重新尝试端侧识别（可触发模型下载）」改为只在内置模型加载失败时出现，不触发系统模型下载。05:1143 测试要点改为「API 26 设备能用内置模型；任何路径都不产生音频文件」。

### 2.6 第 10 节偏好与远程配置

1. 10.2 账号偏好加 `large_text_mode`：`auto_file`（默认）／`always_paste`（审阅 C10）。
2. 10.3 远程配置表：`large_text_threshold` 一行保留 8000（过渡阈值，审阅 C10 说可以保留），说明补「超过阈值**且不止一行**才转文件」。功能开关加下面四个，默认都是 `false`：
   | 键 | 说明 |
   |---|---|
   | `features.offline_queue` | 电脑不在线时，四类生成任务可以排队；关闭时只提示，不提交 |
   | `features.account_connectors` | 账号级连接器和 GitHub 账号级授权；关闭时 GitHub 走设备级（过渡） |
   | `features.project_assistant_delete` | 项目助理删除（M3） |
   | `features.skill_management` | 技能管理（FE-21） |

### 2.7 第 11 节推送令牌与本地提醒

1. 11.1 推送注册路径改为 `/api/app/push/devices/{installation_id}`；补「账号服务的推送通道在 Firebase 项目定下来之前是关闭的（待用户确认），所以没有推送时下面的拉取就是主通道」。
2. 新增 **11.3 拉取兜底（必做，审阅第 1 节第 7 项、C14）**：
   - App 在前台时每 60 秒拉 #88 未读数和 `#85?since=`。
   - WorkManager 唯一周期任务 `inbox-poll`（15 分钟，要求联网），拉 #88、`#85?since=`、#110（把云端提醒写成 11.2 的本地闹钟），以及还没结束的排队任务 #100。
   - 打开 App 时拉一次排队状态。
   - 没有 GMS 的手机同样执行。拉到新结果时用本地通知显示，和推送按 `item_id` 去重。
3. 新增 **11.4 排队任务通知**：`queue_done`、`queue_failed`、`queue_expired` 点开后进入 `me/queue` 里对应的条目或结果；结果所在电脑不在线时，打开页提示「电脑不在线，开机后可查看」。

### 2.8 第 12、14 节

1. 12.2 退出登录：先处理本机还没提交的排队（`LOCAL_PENDING`），询问「保留」或「丢弃」；已提交的服务端排队不会自动取消。退出确认页「草稿数量」旁加「排队中的任务 {n} 项，会在电脑开机后继续处理」。
2. 14 测试要点加：电脑不在线时四类任务排队、对话消息退回草稿、手机没网和电脑不在线同时发生、507／413 时素材和任务保留在本机、语音内置模型在 API 26 上可用。

### 2.9 05 自查

`rg -n "不打包|离线语音模型|reset.*token|邮件链接|createSpeechRecognizer"` 只剩「不做」的说明；`rg -n "设计令牌"` 路径都是 `规范/设计令牌.json`。

---
## 3. 文件 07_开发拆分建议.md

本节自成一体：账号服务承接、排队任务、前端工程约定并入、SR 包都在 07 落地。**改后 07 的章节顺序**：0 使用说明 → 1 拆分原则 → 2 工作包总表 → 3 里程碑 → 4 前端工作包 → **5 前端工程约定（由开发草稿并入）** → 6 已裁定事项 → 7 账号服务工作包 → 8 设计工作包 → 9 测试与验收工作包 → **10 设备上的 Flux 后端工作包（原第 5 节整节移来，内容不删）** → **11 安全与缺陷审查工作包（新增 SR-01–04）** → **12 收尾说明（新增）**。

### 3.1 头部（07:3–5）

1. 07:3 末句「规格与本文件不一致时以 00–06 为准」保留。
2. 07:5 改为：「参考仓库 `/workspace/flux-spec-ref`（qiuli55/flux main，`4a1804f`，2026-11-29），只读；本次修订（2026-12-02）另以 main `a1b9fcd`／`fae0571` 核对（只读，`git -C /workspace/flux show <提交>:<路径>`）。账号服务是 B 机上独立的私有服务，不在参考仓库中；用户已同意按本规格改账号服务（04 第 1.1、19 节），代码在私有仓库 `qiuli55/flux-cloud`，实现方案见 `账号服务改动方案-草稿.md`。首版没有云端 Agent，账号服务不调用模型。」
3. 删除全文所有「不改账号服务」「账号云不改」「只写 OpenAPI、不写实现」类表述（`rg -n "不改|不写实现|另行指定" 07_开发拆分建议.md` 逐条处理）。用词：新写的地方统一用「账号服务」；旧的「账号云」可保留，但第 7 节标题改为「账号服务工作包（账号云）」。

### 3.2 第 0 节

1. **0.1 计数表**（07:13–23）：
   - 路由 48（一级 3、二级及以下 45）→ **52（一级 3、二级及以下 49）**。
   - App 调用的接口 94（55／39）→ **110（已存在 63、待新增（提议）47）**。
   - 字段扩展 13 组不变。
   - 验收用例：先把错字 456 改为 455（审阅错字项），再按本次新增改为「**481 条**（修订前 455 条，本次新增 26 条，见 06 修订说明）」。
   - 工作包 47 → **53**。
2. 07:23 改为：「47 个待新增接口按实现方分为：设备上的 Flux 后端 20 个（#14、#29、#30、#31、#40、#41、#47、#48、#49、#50–#58、#77、#96），账号服务 27 个（#82–#94、#97–#110；全部在 `/api/app/*`，五段式信封）。#5–#9 main 客户端已经在调用，#10、#11 账号服务已有，都改为已存在（04 第 3.5、3.6 节）。」
3. **0.2 编号表**：FE 21 → **24**；BE 9 → **10**；CL 6 → **8**，执行方「账号云开发 bot」改为「账号服务开发 bot」；SR 4（不变，但补「条目见第 11 节」）。
4. **0.4 完成定义**第 6 条「见第 5.3 节」保持（第 5 节现在是前端工程约定，5.3 是归属与改动规则，引用恰好成立）。

### 3.3 第 2 节工作包总表（07:74–122）

1. 在 FE-20 行后加：
   | FE-21 | 技能管理 | 前端 | FE-02、FE-03、FE-04 | BE-06 | M | M2 |
   | FE-22 | 手机审批 `decision` | 前端 | FE-07 | BE-02 | M | M3 之后 |
   | FE-23 | 排队任务 | 前端 | FE-03、FE-04、FE-07 | CL-07、FE-19 | M | M2 |
2. 在 BE-09 后加：`| BE-10 | 排队任务领取与桌面配合 | 后端 | — | CL-02、CL-04、CL-07 | L | M1 起 |`。
3. CL 行：CL-01 规模 M → **S**（不新增接口，只确认 #5–#11 并写 OpenAPI）；加：
   | CL-07 | 任务排队 | 账号服务 | CL-02 | BE-10、CL-04、CL-05 | L | M1 起 |
   | CL-08 | 国内厂商推送通道评估 | 账号服务 | CL-05 | — | S | M2 |
4. SR 行保留，名称不变；「SR-02 服务端与账号云安全审查」改为「服务端与账号服务安全审查」。

### 3.4 第 3 节里程碑与依赖

1. 3.1 M0 出口条件：「48 个路由」→「52 个路由」；「55 个已存在接口」→「63 个已存在接口」；M0 包含加「第 5 节前端工程约定定稿（FE-00 第一份交付物）」。
2. M1 包含加 BE-10、CL-07 开工；M2 包含加 FE-21、FE-23、CL-08；M3 包含加 #96（BE-05）；FE-22 写在「M3 之后」备注。另加一句：账号服务的首个 PR 是「本地已有、线上未部署的改动」（连接器、令牌加密），它要先于 CL-03 上线（账号服务方案第 1、11 节）。
3. 3.2 依赖图补边：CL-02 → CL-07、CL-07 → BE-10、CL-07 → FE-23、CL-04 → CL-07（通知）、BE-06 → FE-21、FE-07 → FE-22。
4. 3.3 关键路径补一句：「电脑关机场景的验收（AC-OR-009、AC-NTF-014、AC-CR-050、AC-ME-005）依赖 CL-07、BE-10，要在 M2 出口前联调。」
5. 3.4 泳道：账号服务泳道加 CL-07、CL-08；前端泳道加 FE-21、FE-23。

### 3.5 第 4 节前端工作包（逐包改）

1. **FE-00**（07:238–248）范围加：
   - 第 5 节前端工程约定是 FE-00 的第一份交付物（已有草稿，见本简报 3.7）。
   - 签名门禁（审阅 C5，必改）：release 及任何要分发的变体**只用官方证书**签名；证书 SHA-256 为 `ec560d8d7ae3a15cc06c876a339e8e7e6190d37aca744e105a839710ba470c05`；找不到官方 keystore 或口令缺失时**构建失败**，不回落 debug 签名，删除现有构建脚本里的默认口令回退（main `apps/mobile-controller/app/build.gradle.kts` 签名段）；口令只从环境变量或不入库的文件读取，**规格、脚本、日志里不出现口令**；CI 用 `apksigner verify --print-certs` 比对指纹；交付物是 APK，不是 AAB；debug 构建不对外分发。
   - 版本口径：以 main 的 0.9.20／versionCode 1005 为准，重做期间不改（第 0.10 节）。
   - 验收用例加 AC-G-053。
2. **FE-01**（07:250）：删去「视觉方向待定」类说明，写「视觉方向『纸间』，深浅两套，已确认；令牌以 `规范/设计令牌.json` 为准」；宋体为打包的 Noto Serif SC 子集，不用 Google 可下载字体；范围加 `ComputerOfflineNotice` 组件与「电脑不在线，开机后自动处理」字符串（只定义一次）。
3. **FE-02**：路由数 52；加 `me/queue`、`me/skills`、`me/skills/{skillId}`、`me/input`；删除深链 `https://flux.qiuli55.top/app/reset`、`/app/verify` 与 App Links；`flux://github-link` 改为过渡期专用，加 `flux://connector-link?connector=&attempt=`。
4. **FE-03**：`{base}` 改为新中转 `{cloud}/api/app/devices/{id}/p`；两个客户端（Flux 后端、账号服务）；`ReplayPolicy`：只有发送消息在续期后带幂等键重发一次；处理 503 `device_offline`、504 `device_timeout`。
5. **FE-04**：加 `queue_tasks` 表和 `queue_staging/` 目录（05 第 3.16 节）、`large_text_mode` 偏好；`ThinkingLevel` 用 main 枚举。
6. **FE-05**（07:298–308）：注册与找回**沿用 main 已在用的接口**（#5–#9，`Account.kt:237-283`，main `a1b9fcd`），注册页加「用户名」字段；验证、重置用验证码，不做邮件链接；登录页不放 GitHub 登录；改密码 #10（`POST /api/auth/password`）、注销 #11（`POST /api/auth/logout/token`）是账号服务已有接口。验收用例 AU-007–010 按 06 新文字执行。
7. **FE-06**：一级页加「电脑不在线」提示条和排队任务入口（AC-CH-015）；设备列表与「全部设备」改用 #105、#106。
8. **FE-07**（07:322–332）：07:326／328 的「第 5.2 节」引用保持（指前端工程约定 5.2）；范围加：电脑不在线时**不发送、不排队**（P5），正文退回输入框草稿，显示「电脑不在线」；直连返回 503 时同样处理；思考档位运行中切换用 #95。手机审批：首版只读「在电脑端处理」，`decision` 的处理在 FE-22。验收加 AC-TH-018、AC-EX-017（运行中切换部分）。
9. **FE-08**（07:338）：大文本三条规则（审阅 C10）：超过阈值**且不止一行**才转文件；转成文件后可以一键改回输入框；`me/input` 可以设为「始终直接粘贴」。Agent 列表不写死，DSH 按服务端（AC-EX-016）；思考档位按 main（AC-EX-017）。验收加 AC-IN-016。
10. **FE-09**（07:350）：删除「不打包模型」与「下载系统模型」；改为 whisper.cpp + `ggml-base-q5_1` 随包，只出 `arm64-v8a`，首次使用不下载，断网可用，Android 8 起可用；系统端侧识别（API 31+）可作加速路径。验收 VO-002／007／008 按 06 新文字，加 AC-VO-011。
11. **FE-10**：主助理与桌面「主助理」是同一个实体（审阅 C11）；电脑不在线时助理消息留在草稿（不排队）；项目助理删除（M3，#96，开关）；`blocked_actions` 处理 `device_offline`。验收加 AC-AS-010、AC-ST-008、AC-PA-021、AC-PA-022。
12. **FE-11／FE-12／FE-13**：电脑关机时已缓存的创作照常预览，轻量编辑存成本机草稿、电脑在线后保存；新建需要生成的创作在电脑不在线时排队（`create_doc`／`create_page`／`create_design`）（AC-CR-050）；FE-12 加原生画布与 #44 预览 HTML 的对照测试（AC-CR-034）。
13. **FE-14**（按账号服务方案 6.7 重写范围）：接收分享、素材卡、预览、本地草稿、「用于对话」离线可用；点「整理」时，有可以直连的电脑就经中转调 #47、#48；没有就提示「电脑不在线，开机后自动处理」，确认后逐个上传 #97、建 `kind=organize` 任务 #99，进入排队状态页（状态、阶段、进度、过期时间、取消、失败时重试、「已用 X / 200 MB」）（AC-OR-009）。删除「不要求电脑在线」一类表述。
14. **FE-15**：网页提取在手机本地完成（清洗 HTML、转 Markdown 或单文件 HTML），直接存成创作草稿，不排队、不依赖电脑（P4，AC-BR-012）；首版不调用 #49。
15. **FE-17**（07:446）：GitHub 用账号级授权（`/api/app/connectors/{id}`，#82–#84、#107–#109），App 用 Custom Tabs 打开授权页，回跳只带 `attempt`，不接触 `code`（AC-CON-018）；设备级 #78–#81 只在开关关闭时过渡使用。
16. **FE-19**（07:470–475）：推送路径 `/api/app/push/devices/{installation_id}`；账号服务的推送通道在 Firebase 定下来之前关闭，拉取是主通道：前台每 60 秒、WorkManager 每 15 分钟拉 #88 和 `#85?since=`，#110 写本地闹钟，打开 App 拉 #100；处理 `queue_done`／`queue_failed`／`queue_expired`。验收加 AC-NTF-012、013、014。
17. **FE-20**（07:482）：签名门禁同 FE-00；APK ≤ 150 MB 在 CI 检查（硬上限）；Whisper 包体按 AC-PERF-040 新文字；性能阈值只跟踪不阻断（裁定第 10 项）。
18. 在 FE-20 之后新增三个包，**用第 0.3 节的 7 字段格式**：

**FE-21 技能管理**
| 项 | 内容 |
|---|---|
| 范围 | 1. 路由 `me/skills`（技能列表：名称、来源、启用状态）与 `me/skills/{skillId}`（详情、启用或停用、移除）。<br>2. 模块 `:feature:skills`；入口在「我的」。<br>3. 只调用 BE-06 第二段提交并登记到 04 总表的技能管理接口；接口未就绪时入口受 `features.skill_management` 隐藏。<br>4. 电脑不在线时只读缓存，写操作禁用并说明（需要电脑判断状态）。 |
| 不含 | 技能的执行（发送时选技能属 FE-08）；桌面端 Agent 能力配置（`/agent-capabilities`，App 不调用） |
| 依赖 | 硬：FE-02、FE-03、FE-04；软：BE-06 |
| 产出 | 两个页面、仓库、截图测试（浅色、深色）、单元测试 |
| 规格章节 | 00 第 4 节；01 新增「技能管理」页；04 第 10.6 节；审阅 C8 |
| 验收用例 | AC-IN-013（技能选择部分，协同 FE-08）；管理接口编号后由 QA-02 补用例 |
| 规模 | M |

**FE-22 手机审批 `decision`**
| 项 | 内容 |
|---|---|
| 范围 | 1. 在消息流中为 `decision` 提供「批准」「拒绝」。<br>2. 提交前二次确认；提交走幂等键。<br>3. 电脑不在线时禁用（需要电脑判断状态），不排队。 |
| 不含 | `plan_card` 编辑；`secure_input`（永远不上手机） |
| 依赖 | 硬：FE-07；软：BE-02（审批接口立项后移入 04 总表并计数） |
| 产出 | 审批卡组件、测试 |
| 规格章节 | 01 第 6.10.8 节；04 第 17 节「执行决策与审批」行；审阅第 1 节第 6 项 |
| 验收用例 | 立项时由 QA-02 补；首版只验证只读卡（现有用例） |
| 规模 | M |

**FE-23 排队任务**
| 项 | 内容 |
|---|---|
| 范围 | 1. 路由 `me/queue`：排队任务列表（标题、状态、阶段与进度、目标电脑、提交时间、过期时间），顶部显示「已用 X / 200 MB」（#104）；详情页有时间线、「取消」（`queued`／`claimed`／`running` 都可以点，后两种显示「正在通知电脑停止」）、失败时「重试」（#103）。<br>2. 排队入口：素材整理（与 FE-14 共用）、新建创作生成（FE-11／FE-13）；统一提示「电脑不在线，开机后自动处理」，并写清「24 小时内开机才会处理」。<br>3. `QueueRepository`：上传 #97、删除 #98、建任务 #99（`client_operation_id` 幂等）、列表 #100、详情 #101、取消 #102、重试 #103、用量 #104；507／413 时素材和任务留在本机（`LOCAL_PENDING`），不丢。<br>4. 直连失败（503 或超时）改为排队时沿用同一个 `client_operation_id`。<br>5. `queue_done`／`queue_failed`／`queue_expired` 通知的落地页；结果所在电脑不在线时提示「电脑不在线，开机后可查看」；拉取兜底与 FE-19 共用 WorkManager 任务。<br>6. 状态机按 03 第 23 节。 |
| 不含 | 领取与执行（BE-10）；账号服务侧（CL-07）；对话消息（不排队，FE-07） |
| 依赖 | 硬：FE-03、FE-04；软：CL-07、FE-14、FE-19 |
| 产出 | `me/queue` 页与详情、排队组件、仓库和测试（重复提交幂等、参数冲突 409、取消竞态、执行中取消、过期、重试、配额 413、全站满 507） |
| 规格章节 | 03 第 23 节；04 第 19.4 节；05 第 2.12、3.16 节；02 第 7.6、10.22 节 |
| 验收用例 | AC-ME-005、AC-OR-009（协同 FE-14）、AC-CR-050（排队部分）、AC-NTF-014（协同 FE-19）、AC-API-049（客户端部分） |
| 规模 | M |

### 3.6 原第 5 节「设备上的 Flux 后端工作包」→ 新第 10 节

1. 把 07:492–608 整节剪切到第 9 节之后，标题改为「## 10. 设备上的 Flux 后端工作包」，内容不删。
2. 全文指向旧后端第 5 节的引用改为第 10 节；**07:614「第 4、5 节中『第 6 节第 n 项』」改为「第 4、10 节中…」**。
3. **BE-03**（07:526–536）：思考能力复用 main（`GET /api/v1/agent-runtime/thinking`，`agent_runtime.py:14`；#95 `tasks.py:973`，`a1b9fcd`；枚举 `none/low/medium/high`，`thinking.py:50-56`），`/execution/catalog` 只聚合；DSH 按服务端是否启用返回，不写死隐藏（审阅 C6、C7）。
4. **BE-04**：裁定第 1 项（Cursor 与 Antigravity）按审阅第 1 节第 1 项的定稿文字写；没接入的显示不可用；账号服务只在连接器目录里预留条目（不可用）。
5. **BE-05**：#50 返回的主助理和桌面 `AssistantPage.tsx` 是同一个实体（审阅 C11）；加 #96 删除项目助理（M3）。
6. **BE-06**（07:567）：把「不做技能管理」改为「**做技能管理（FE-21）**」；范围加第二段：技能管理接口（列表、详情、启用或停用、移除），提交 OpenAPI 后登记进 04 总表；参考现有 `capabilities.py`（main `fae0571`）。
7. **BE-07**：#44 预览 HTML 作为原生画布的一致性基准（审阅 C12）。
8. **BE-08**（按账号服务方案 6.6 重写）：#47、#48 的接口和规则不变，电脑在线时手机经中转直连。新增排队消费适配：电脑领到 `kind=organize` 的任务后在本机调用同一套服务执行；用排队任务的 `task_id` 作为本地 `client_operation_id`，重复领取不会重复生成；按阶段（`read`／`organize`／`save`）发心跳；完成后带 `artifact_id` 调 `complete`。直连和排队两条路径用同一套幂等键（账号服务方案 8.3），写进验收。不再向账号服务提交 `organize_done`／`organize_failed` 事件。#49 首版不在 App 调用路径上，可以推迟。
9. 新增 **BE-10 排队任务领取与桌面配合**（7 个字段；按账号服务方案第 8 节）：

| 项 | 内容 |
|---|---|
| 范围 | 1. 新模块 `backend/flux/cloud/queue_worker.py`：只在已登录、已注册设备、且「允许处理手机排队任务」打开时运行。<br>2. 拉取时机：启动且云端会话有效后、中转 WebSocket 重连成功后、空闲时每 60 秒调 `pending`（`count > 0` 才 `claim`）、一个任务结束后马上再拉、用户在桌面点「立即处理」时；网络失败时从 60 秒退避到最长 5 分钟。<br>3. 领取和执行：每台电脑同时 1 个任务；按 `kind` 分给本机服务（`organize` → BE-08，`create_*` → 创作服务），模型用本机配置；素材下载到临时目录、校验 sha256，执行完删除。<br>4. 心跳和取消：每 30 秒心跳；收到 `cancel_requested=true` 就停止、回滚未完成的写入，再调 `cancel-ack`。<br>5. 幂等：本地操作用 `task_id` 作为 `client_operation_id`；被重复领取时，本地已有结果就直接 `complete`。<br>6. 关机、退出登录、关掉开关时，对持有的任务调 `release`；异常断电靠租约超时。<br>7. 启动时 `PUT /api/app/device/{id}/profile` 上报 `accepts_queue`、`queue_kinds`、版本。<br>8. 电脑上建的提醒调 #91；对话完成等事件调 `/api/app/device/{id}/events`（按 `event_id` 幂等）；账号级连接器令牌从 `/api/app/device/{id}/connectors/{cid}/token` 取。<br>9. 设备代理（`scripts/device_agent.py:42`、`90-94`）放开 `Idempotency-Key`、`X-Request-Id` 的转发（与 CL-02 联调）。<br>10. 桌面端：设置页开关「允许处理手机排队任务」（默认开）；托盘提示「正在处理手机任务：{title}」，可以暂停（触发 `release`）；退出流程等后端返回，最多 3 秒。 |
| 不含 | 账号服务侧的队列与存储（CL-07）；App 侧（FE-23） |
| 依赖 | 软：CL-02、CL-04、CL-07 |
| 产出 | `queue_worker.py`、桌面开关与托盘提示、测试（用假账号服务测领取到完成的全流程；租约超时后重新领取不重复产出；取消；`release`；素材过期返回 `attachment_expired`；别的账号的设备令牌不能访问） |
| 规格章节 | 04 第 19 节；03 第 23 节；账号服务方案第 8 节 |
| 验收用例 | AC-OR-009（电脑端部分）、AC-CR-050（排队部分）、AC-NTF-014（事件部分）、AC-API-057（直连与排队幂等） |
| 规模 | L |

### 3.7 新第 5 节：前端工程约定（并入开发草稿）

**开发草稿已找到**：`规格/07-第5节-前端工程约定-草稿.md`（5.0–5.11）。处理：

1. 把草稿正文（从「## 5.0」到文末）整体插入 07 第 4 节之后，标题改为「## 5. 前端工程约定」，原「## 5.x」降为「### 5.x」、「### 5.x.y」降为「#### 5.x.y」。小节号 5.1、5.2、5.3 保持（07:57、07:236、07:242、07:328 的引用由此成立）。
2. 删除草稿头部的「状态：草稿，待 @产品 确认」与优先级一行「三者冲突时：追加裁定 > 审阅报告 > 本节 > 00–07」。改为：「本节与 00–06 不一致时，以 00–06 为准；发现不一致时提出修改规格，不在本节另立规则。」
3. 草稿里要按决定 B–F 改的地方：
   - 5.0 表「首版范围」行的落点：「账号服务新增部分标『待账号服务方案』」改为「账号服务新增部分按 04 第 19 节和账号服务方案实现，路径 `/api/app/*`，五段式信封」。「电脑不在线」行改为：「可以排队的四类生成任务进队列；对话和助理消息不排队，留在草稿；不需要模型的功能在手机本地可用」（P5）。
   - **5.2.7** 标题去掉「接口待账号服务方案」。按 04 第 19.4 节改：
     - `QueuedTask` 改名 `QueueTask`，`queueId` 改名 `taskId`，`clientMessageId` 改为 `clientOperationId`。
     - `kind` 改为 `ORGANIZE`／`CREATE_DOC`／`CREATE_PAGE`／`CREATE_DESIGN`／`Unknown(raw)`，删去 `SEND_MESSAGE`、`NEW_THREAD`、`ASSISTANT_MESSAGE`、`EXTRACT_TO_CREATION`。
     - 状态改为 `QUEUED`／`CLAIMED`／`RUNNING`／`SUCCEEDED`／`FAILED`／`CANCELLED`／`EXPIRED`／`Unknown(raw)`。
     - 能力分级表：`NEEDS_COMPUTER` 拆成 `QUEUEABLE`（四类生成任务，电脑不在线时排队）和 `NEEDS_COMPUTER`（对话、助理消息：电脑不在线时留草稿，不排队）；再加 `NEEDS_COMPUTER_STATE`（停止、接着干、开副本、切换执行设置、密钥检查、订阅登录、审批：禁用）。`LOCAL` 一行里的「网页阅读与本地正文提取」改为「网页提取（存成创作草稿，P4）」。
     - 规则 1「发送路径」改为：只有 `QUEUEABLE` 入口走「`canDirect` → 直连；否则排队；直连 503 或超时 → 用同一个 `clientOperationId` 改排队」。
     - 规则 2：排队项显示在 `me/queue`、素材整理进度页和创作列表，不显示在对话列表。
     - 规则 3：推送通道在 Firebase 定下来之前关闭，拉取兜底为主（前台 60 秒、WorkManager 15 分钟）。
     - 规则 4：表名 `queued_tasks` 改为 `queue_tasks`（与 05 一致）。
     - 规则 5：占位端点换成 04 的 #97–#104、#105；`ComputerPresence` 的 `ACCOUNT_SERVICE` 来源就是 #105；`RELAY_PROBE` 只作过渡。
     - 规则 6：不需要模型的写操作（轻量编辑保存、通知已读等）留在本机，电脑在线或联网后执行，不进账号服务队列（这一条和账号服务方案一致，改为已裁定）。
     - 取消：`queued` 直接取消；`claimed`／`running` 显示「正在通知电脑停止」，以服务端最终状态为准；删除「已开始执行，去对话里停止」。
   - **5.5.1** 表 `me/security/password` 行：「待账号服务」改为「#10 是账号服务已有接口，直接做」；路由表加 `me/queue`（FE-23）。
   - **5.5.2** 来源表：`{base}` 改为 `{cloud}/api/app/devices/{device_id}/p`；账号服务行删掉「不改代码，直到用户/产品给出改动方案」，改为「身份接口在 `/api/auth/*`（已存在）；新接口在 `/api/app/*`（04 第 19 节）」。端点编号「沿用 #1–#94，新增从 #95 起」改为「沿用 04 第 2.2 节 #1–#110，再新增从 #111 起，先在 04 登记」。`PENDING_ACCOUNT_SERVICE` 的含义改为「账号服务待新增（04 第 19 节），默认关闭，按功能开关打开」。
   - **5.7 第 1 项**：删除构建机上 keystore 的具体路径和证书 DN 的描述，只保留「路径和口令从环境变量或不入库的文件读取」；指纹写完整 SHA-256（见本简报第 0.10 节）；不写任何口令。第 3 项「推送设备注册（#93/#94）属账号服务待确认」改为「#93、#94 在 `/api/app/push/devices`（CL-05）；推送通道在 Firebase 定下来之前关闭，兜底拉取是主通道」，「定期拉未读」的周期写成前台 60 秒、后台 15 分钟。
   - **5.11**：「已裁定」表保留，再加一行「账号服务首版范围｜推送、账号级连接器、中转、任务排队；P1–P7 见账号服务方案｜5.2.7」。「仍待拍板」第 1 项改为已裁定（决定 B、C、E、F；04 第 19 节）；第 2 项改为已裁定（见上面规则 6）；第 3 项保留为待产品与验收确认（CI 里的签名密钥由产品和验收确认，开发不读取）；新增一项「Firebase 项目与 FCM 凭据：待用户确认」。
   - 全节 `rg -n "设计令牌"`：路径都是 `规范/设计令牌.json`（决定 D4）。
4. 并入后，在 README「落地规格索引」写明「开发草稿已并入 07 第 5 节」。**草稿文件保留，不删**（由产品决定是否归档）。

### 3.8 第 6 节「需产品裁定的事项」→「已裁定事项」

1. 标题改为「## 6. 已裁定事项（2026-12-02）」；引言改为「以下 15 项已由产品裁定（产品审阅-2026-12-02 第 1 节，以及之后的追加裁定）。第 4、10 节中『第 6 节第 n 项』指本表编号。」
2. 表头「裁定前的做法」改为「裁定」，每行换成审阅第 1 节的裁定文字。其中按追加决定改写的：
   - 第 2 项：登录页不放 GitHub 登录；保留 `flux://auth` 解析；GitHub 只在连接器里。
   - 第 5 项：项目助理可以删除（M3，#96），只删助理，不删对话。
   - 第 6 项：首版只读，显示「在电脑端处理」；M3 之后 FE-22 只做 `decision`；`secure_input` 永远不上手机。
   - 第 7 项：账号服务推送走 provider 抽象，Firebase 项目定下来之前关闭（待用户确认）；拉取兜底必做；国内厂商推送由 CL-08 评估。
   - 第 11 项：只有发送消息在续期后带幂等键重发一次（决定 D1；03 第 4.3 节和 04 第 1.4 节的文字已统一）。
   - 第 12 项：账号服务按本规格改造（决定 B、C、E、F），代码在私有仓库 `qiuli55/flux-cloud`，按包提 PR，合并要用户同意；部署前先告诉产品，并和 flux 的部署错开。
   - 第 13 项：不做邮件链接，不做 App Links；注册和找回用验证码（决定 D2）。
   - 第 14 项：基准设备是用户的 USB 手机加一台 API 26 设备。
3. 表后加一句：「还没定的事项见 04 第 19.7 节（Firebase 项目与 FCM 凭据；账号服务方案整体确认）。」

### 3.9 第 7 节账号服务工作包

1. 引言（07:638）改为：「账号服务是 B 机上独立的私有服务，代码在 `qiuli55/flux-cloud`；实现方案见 `账号服务改动方案-草稿.md`（下称账号服务方案）。」通用要求改为：
   - 第 1 条：路径、字段、错误码以 04 第 3、13.6、14、15、19 节为准；先提交 OpenAPI 片段，QA-02 和对应前端包核对后**实现并上线**。
   - 第 2 条：账号服务已有的 `/api/auth/*`、`/api/devices` 保持现有格式；**新增的 App 专属接口全部在 `/api/app/*`，统一用五段式信封**（AC-API-058）。
   - 第 3 条补：电脑调用账号服务用按账号隔离的设备令牌；别的账号的资源一律 404。
   - 第 4 条（频率限制）保留。
   - 第 5 条补：服务端之间的接口包括电脑上报能力、领取和回报排队任务、下载素材、提交事件、建提醒（#91）、取账号级连接器令牌，以及服务方 OAuth 回调。
   - 新第 6 条：**账号服务不调用模型，不保存平台或用户的模型密钥，不解析、不预览素材内容。**
   - 新第 7 条：共享文件只在末尾追加；新表都用 `app_` 前缀，迁移编号用 1000–1999 段（账号服务方案第 3、4 节）。
2. **CL-01**（07:646–656）范围整格换成：
   1. **不新增接口**。确认已有的 #5–#9（main 客户端在用：`Account.kt:237-283`，`a1b9fcd`）和 #10 `POST /api/auth/password`、#11 `POST /api/auth/logout/token`，把真实的请求、响应、错误码写进 OpenAPI，并写明它们不是五段式信封。
   2. 补测试：登录失败过多时返回 429 和 `Retry-After`。
   3. 《会话策略说明》：改密码带 `refresh_token` 时只踢掉其他端。
   4. 不做邮件链接、`assetlinks.json`、GitHub 登录。
   不含、依赖保持；验收用例改为 AU-007–010（新文字）、API-005、API-008；规模 S。
3. **CL-02**（07:658–668）范围换成账号服务方案 6.2：新中转 `ANY /api/app/devices/{device_id}/p/{path}`（老路径不动；透传 `Idempotency-Key`、`X-Request-Id`，回传 `Retry-After`；缺省时生成 `X-Request-Id`；不记录正文；只能转发到本账号的电脑）；#105 `GET /api/app/devices`（加 `online`、`accepts_queue`、`last_queue_poll_at`）；`PUT /api/app/device/{device_id}/profile`；#106 `GET /api/app/conversations?device=all`（离线电脑列在 `metadata.unavailable_devices`）；设备令牌按账号隔离；《按用户隔离审计表》覆盖所有 `/api/app/*`，补两个账号交叉访问的测试；与 BE-10 联调设备代理的请求头白名单（`scripts/device_agent.py:42`、`90-94`）。验收加 AC-API-047、AC-API-057。
4. **CL-03**（账号服务方案 6.3）：前置是「本地已有、线上未部署的改动」先在 `qiuli55/flux-cloud` 单独提 PR 上线。接口：#82 目录、#107 列表、#108 详情、#109 断开、#83 发起授权、#84 查询授权结果；电脑取令牌接口（不计数）；授权失效生成 `connector_reauth` 通知；令牌沿用现有 `github_connections`／`mcp_connections`。首版要求用户在连接器里重新授权一次 GitHub。**与方案的差异**：方案 6.3 让 App 调 `POST …/oauth/callback`；本规格按审阅 C9 改为服务端 HTTPS 回调 + #84 查询，App 不接触 `code`，CL-03 开工前先改方案。验收加 AC-CON-018。
5. **CL-04**（账号服务方案 6.4）：#85–#90、#92、#110 都在 `/api/app/...`，五段式信封；#91 和事件接口给电脑用（设备令牌，按 `event_id` 幂等）；新增通知类型 `queue_done`、`queue_failed`、`queue_expired`、`connector_reauth`；提醒每 30 秒扫描一次，重启后补发并注明延迟；通知保留 30 天；`title`／`body` 过密钥红线，`target.route` 只接受白名单里的路由名；说明自动化（桌面 #70）不是提醒。验收加 AC-NTF-012。
6. **CL-05**（账号服务方案 6.5）：#93、#94 在 `/api/app/push/devices/{installation_id}`，注册记录绑定会话；发送走 provider 抽象（`none`／`fcm`），**Firebase 定下来之前是 `none`**，条目照常入库；FCM 只发 data message，负载按 04 第 15.2 节；`UNREGISTERED` 时删除注册。凭据文件由用户放到 B 机，不进代码仓库。
7. **CL-06**：`client_config` 的键加第 0.7 节四个开关；07:720–726 功能开关表加四行：
   | `features.offline_queue` | #97–#104 | CL-07、BE-10、FE-23 | AC-OR-009、AC-CR-050、AC-ME-005、AC-NTF-014、AC-API-049 |
   | `features.account_connectors` | #82–#84、#107–#109 | CL-03 | AC-CON-018 |
   | `features.project_assistant_delete` | #96 | BE-05 | AC-PA-022 |
   | `features.skill_management` | BE-06 第二段 | BE-06、FE-21 | 由 QA-02 补 |
   原来 `large_text_threshold 改为 10000` 一行保留。
8. 新增 **CL-07 任务排队**、**CL-08 国内厂商推送通道评估**（7 个字段）：

**CL-07 任务排队**
| 项 | 内容 |
|---|---|
| 范围 | 1. App 接口 #97–#104（账号服务方案 5.4）：上传、删除素材，建任务（`client_operation_id` 幂等，参数不同 409），列表、详情、取消（幂等）、重试、用量。<br>2. 电脑端接口（设备令牌，不计数）：`pending`、`claim`（签租约，明文只给一次）、素材下载（校验租约）、`start`、`heartbeat`、`complete`、`fail`、`release`、`cancel-ack`。<br>3. 状态机按 03 第 23 节；租约 120 秒，心跳 30 秒，每台电脑同时最多 1 个租约；最多领取 3 次。<br>4. 期限与空间：任务和素材 24 小时过期；结束后记录保留 7 天；每人 200 MB、单文件 50 MB、每任务 5 份、全站 1 GB；满了返回 413／507，不静默丢任务（P1）。<br>5. 素材落盘加密，不进日志，不进导出；注销账号时一起删除。<br>6. 清理任务每 60 秒一轮（租约到期、过期、删素材、删记录）。<br>7. 结束时生成 `queue_done`／`queue_failed`／`queue_expired` 通知（CL-04）。<br>8. **不解析、不执行任务内容，不调用模型**；`params` 不得含密钥，命中就拒收。 |
| 不含 | 任务执行（BE-10、BE-08）；App 界面（FE-23） |
| 依赖 | 硬：CL-02；软：BE-10、CL-04、CL-05 |
| 产出 | OpenAPI、实现、`app_queue_*` 表与迁移、测试（账号服务方案第 9 节第 3–7 条）、部署前的资源实测表（账号服务方案第 10 节） |
| 规格章节 | 04 第 19.3、19.4 节；03 第 23 节；账号服务方案第 5 节 |
| 验收用例 | AC-API-049、AC-NTF-014（服务端部分）、AC-BAN-023（服务端部分） |
| 规模 | L |

**CL-08 国内厂商推送通道评估**
| 项 | 内容 |
|---|---|
| 范围 | 1. 评估国内主要手机厂商推送通道的接入成本和送达率。<br>2. 结论：接不接、接哪些、对接口的影响（应该为零：接口和负载不变，只多一种令牌类型）。 |
| 不含 | 实际接入（另立包） |
| 依赖 | 硬：CL-05 |
| 产出 | 《推送通道评估》 |
| 规格章节 | 04 第 15 节；05 第 11 节 |
| 验收用例 | 无（评估包）；兜底由 AC-NTF-013 覆盖 |
| 规模 | S |

### 3.10 第 8 节 DS-01（07:732–746）

1. 范围加第 8 项：补画（浅色、深色各一）：注册页「用户名」字段、验证码验证页、验证码重置页、DSH 在执行设置中的位置、电脑不在线提示条、对话里「电脑不在线」的草稿提示、素材整理的排队状态页、`me/queue` 页、项目助理删除确认、技能管理两页、`me/input` 页。
2. **删除第 7 项**（「若保留 GitHub 登录…补画」），因为已裁定不保留。
3. 「不含」改为「改动已确认的『纸间』配色与组件体系」；令牌路径 `规范/设计令牌.json`。

### 3.11 第 9 节测试与验收

1. 07:750「06 的 456 条用例」→「06 的 481 条用例（修订前 455 条）」。
2. 分配表：第 1–13 节 286 → **306**；第 14 节 API 41 → **46**；第 19 节 BAN 21 → **22**；其余不变；合计 481。表中模块列加 `ME`、`CON`、`NTF` 已在内，不用改。
3. 07:763 说明段（如有 456 或分配说明）同步改为 481。
4. 07:769（QA-01 或计数句）中的 456 → 先按错字改 455，再按新增写 481（同上）。
5. **QA-01**：样例数「55 个已存在接口」→「63 个」；加一台可以关机的测试电脑（06 第 0.3 节）。
6. **QA-02**：核对 110 个接口、13 组字段扩展；账号服务新接口逐条检查 `/api/app/*` 和五段式信封（AC-API-058）；中转透传、离线 503、直连失败改排队时沿用同一个 `client_operation_id`（AC-API-057）。
7. **QA-03**：加「电脑关机场景」：关机 → 发消息（应留草稿）、整理和新建创作（应排队）、网页提取（本地完成）、预览和轻量编辑（本地）、提醒（照常）→ 开机 → 排队任务自动处理 → 通知（推送关闭时靠拉取）。
8. **QA-06**（07:825–835）范围第 1 项改为：「基准设备：用户的 USB 手机（中端）+ 一台 API 26 设备（低端），已裁定（第 6 节第 14 项）。」第 3 项补「APK ≤ 150 MB 是硬上限（FE-20 的 CI），不属于只跟踪的阈值」。
9. 计数句「AC-PERF-001–041（20 条）」保持（PERF 不新增）。

### 3.12 新第 11 节：安全与缺陷审查工作包（SR-01–04）

在第 10 节后新增「## 11. 安全与缺陷审查工作包」。引言：「SR 包由不同于开发包的 bot 执行；每次审查输出《审查记录》（发现、严重度、责任包、结论），阻断级问题未关闭不得合并或发布。」四个包用 7 字段格式：

**SR-01 App 安全审查**
| 项 | 内容 |
|---|---|
| 范围 | 1. 令牌与秘密：Keystore 参数、SQLCipher、日志打码、`SavedStateHandle` 不存密码与验证码、截图与最近任务遮罩。<br>2. 网络：只允许 HTTPS，无明文例外，证书校验；中转请求头不泄露令牌。<br>3. WebView 与内置浏览器：JS 接口白名单、文件访问关闭、提取脚本注入范围。<br>4. 深链：`flux://auth`、`flux://connector-link` 参数校验（`attempt` 只与内存值比对；不接受 `code`）；无邮件链接与 App Links。<br>5. 分享与文件：`FileProvider` 范围、导入文件大小与类型校验。<br>6. 签名与发布：只用官方证书（SHA-256 见 FE-00），无默认口令回退，debug 包不分发，APK 内无口令与密钥。<br>7. 排队：上传前提示「素材会在云端保存 24 小时」、`queue_staging/` 提交或取消后清除、通知负载不含正文。 |
| 不含 | 服务端（SR-02）；功能缺陷（SR-04） |
| 依赖 | 软：FE-03、FE-04、FE-15、FE-17、FE-19、FE-23 |
| 产出 | 每个里程碑一份《App 安全审查记录》；发布前签字 |
| 规格章节 | 04 第 1.4、1.5、13、19 节；05 第 4、5、11 节；06 第 15、19 节 |
| 验收用例 | AC-SEC-001–003、AC-G-053、AC-DATA（安全相关条目，主责 QA-03） |
| 规模 | L |

**SR-02 服务端与账号服务安全审查**
| 项 | 内容 |
|---|---|
| 范围 | 1. 多用户隔离：所有 `/api/app/*`、新旧中转、设备令牌按账号隔离（越权测试）。<br>2. 中转：请求头透传白名单、`Authorization` 不外传、503／504 行为、请求大小与时长上限。<br>3. 排队与素材：幂等、参数冲突、取消竞态、租约令牌只给一次且过期后结果拒收、配额 200 MB／单文件 50 MB／全站 1 GB、24 小时删除确实执行、摘要打码。<br>4. 连接器：OAuth `state` 校验、服务端回调、令牌加密托管、App 不接触 `code`。<br>5. 推送：负载打码；退出登录、改密码踢会话、注销账号后不再推送；FCM 凭据不进仓库。<br>6. 素材落盘加密、不进日志和导出；B 机磁盘保护（`MIN_FREE_MB`）生效。<br>7. 账号服务不调用模型、不保存模型密钥、不解析素材（代码与配置检查）。<br>8. Flux 后端新增接口（#96、BE-06 第二段、BE-10 的领取与回报）的鉴权和输入校验。 |
| 不含 | App 侧（SR-01） |
| 依赖 | 软：各 BE、CL 包 |
| 产出 | 每个里程碑一份《服务端安全审查记录》 |
| 规格章节 | 04 第 1.4、13.6、14、15、19 节 |
| 验收用例 | AC-API-049、AC-API-057、AC-API-058（安全部分）、AC-BAN-023（服务端部分） |
| 规模 | L |

**SR-03 架构与禁止项审查**
| 项 | 内容 |
|---|---|
| 范围 | 1. 每个合并请求按第 5 节检查：模块依赖方向、唯一归属、`owner-ok:<包号>` 标签。<br>2. 06 第 19.1 节扫描清单（群聊、终端、位置权限、明文、旧入口、英文界面词、密钥托管等）零命中；补全第 5.9 节规则。<br>3. 「电脑不在线」不得假装完成：对话消息不能显示已发出，排队任务没有 `succeeded` 不能显示完成；账号服务侧不得出现模型调用（AC-BAN-023）。<br>4. 端点只能来自 `EndpointCatalog`，且在 04 总表登记。 |
| 不含 | 功能正确性（QA-03） |
| 依赖 | 软：全部 FE |
| 产出 | 扫描规则与 CI 任务；每个合并请求的审查结论 |
| 规格章节 | 07 第 5 节；06 第 19 节；00 第 1.3 节 |
| 验收用例 | AC-BAN-001–023（执行，QA-03 复核） |
| 规模 | M |

**SR-04 状态机与缺陷审查**
| 项 | 内容 |
|---|---|
| 范围 | 1. 对照 03 逐个状态机审查实现：发送、流式、待核对、续期、助理、创作保存、整理、连接器、推送。<br>2. **排队任务状态机**（03 第 23 节）：每条转换都有测试；租约超时退回、次数用完转失败、执行中取消、过期、重试、`release` 不计次数；两台电脑同时领取只有一台拿到；推送关闭时靠拉取发现结果。<br>3. 电脑在线状态（03 第 20.1 节）：离线、恢复、多台电脑、直连失败改排队。<br>4. 缺陷分级与回归：P0 缺陷关闭前不进入下一个里程碑。 |
| 不含 | 安全（SR-01、SR-02） |
| 依赖 | 软：FE-04、FE-07、FE-08、FE-10、FE-23 |
| 产出 | 《状态机审查记录》；缺陷清单 |
| 规格章节 | 03 全文；05 第 9 节 |
| 验收用例 | 03 对应的 06 用例（主责 QA-03）；AC-ME-005、AC-OR-009（状态部分） |
| 规模 | L |

### 3.13 新第 12 节：收尾说明

在文末新增「## 12. 收尾说明」：
1. 本文件 2026-12-02 修订：视觉方向「纸间」已确认；首版没有云端 Agent，账号服务不调用模型；账号服务按 04 第 19 节和账号服务方案承担推送与通知、账号级连接器、中转、任务排队四件事；电脑关机时不需要模型的功能在手机本地可用，四类生成任务排队，对话如实显示「电脑不在线」；前端工程约定并入第 5 节；原后端工作包移到第 10 节；新增 SR 包第 11 节。
2. 计数口径：路由 52，接口 110（63／47），字段扩展 13 组，验收用例 481，工作包 53。任何新增接口先在 04 第 2.2 节登记编号，再改本文件计数。
3. 还没定的：Firebase 项目与 FCM 凭据（待用户确认）；账号服务方案整体确认（待产品确认）；连接器回调方式与方案的差异（CL-03 开工前改方案）。见 04 第 19.7 节。

### 3.14 07 自查

- `rg -n "456|47 个|94（|55 个|48 个|不改账号|不写实现|常驻创作库|assetlinks|App Links" 07_开发拆分建议.md` 没有残留（「修订前 455」除外）。
- `rg -n "^## " 07_开发拆分建议.md` 顺序为 0–12。
- FE-21、FE-22、FE-23、BE-10、CL-07、CL-08、SR-01–04 都是 7 个字段。

---
## 4. 文件 03_状态机.md

### 4.1 引用与错字

1. 03:189 `tasks.py:1190-1219` → `backend/flux/api/v1/tasks.py:1321`（main `fae0571`；`a1b9fcd` 为 `:1262`）。其余第 0.9 节表中属于 03 的行，照表替换。
2. 03:402 `backend/flux/main.py:127-131` 若第 0.9 节表有新行号，照表替换；没有则保留。

### 4.2 第 3 节目标对话（项目助理）

3.1 状态与操作矩阵加一行「目标对话所在电脑不在线（`blocked_actions` 含 `device_offline`）」：读历史可用（读本机缓存）；接着干、开副本、先停止都不可用，说明「电脑不在线，开机后再处理」；不排队（需要电脑判断状态）。

### 4.3 第 4 节消息发送状态机

1. 4.1 状态图加一个分支：`提交中 → 电脑不在线（未发出）`，条件是「发送前 #105 显示没有可以直连的电脑，或请求返回 503 `device_offline`」。进入后正文退回输入框草稿，气泡不保留；界面显示「电脑不在线」（02 第 7.6 节）。**对话消息不排队**（P5），不显示「已发出」。电脑恢复在线后由用户自己再发。
2. 4.2 表加「电脑不在线（未发出）」行：输入框保留正文，上方 `Note warn`「电脑不在线，消息已留在草稿，开机后再发送」。
3. 4.3 失败分类的 401 行（03:402）改为：「先静默续期一次；**只有发送消息在续期后带同一个幂等键（`client_message_id`、`Idempotency-Key`）重发一次**；其他写请求不自动重发。续期失败就提示重新登录，消息保留为『发送失败』。」（决定 D1，和 04 第 1.4 节同一句话）
4. 4.3 加两行：503 `device_offline` → 见上；504 `device_timeout` → 「状态待核对」（4.4）。
5. 4.5 第 3 条（03:425）「离线排队恢复后」改为「手机没网时的待发送队列恢复后」，补一句「电脑不在线时消息不发送，也不自动重试」。

### 4.4 第 6 节临时子任务（03:523–551）

6.2 中已有的「排队中／等待中」保留原义（服务端子任务排队），另加一条转换：子任务需要的电脑不在线 → 「等电脑开机」（显示「电脑不在线」），电脑上线后回到原状态。写明这和第 23 节账号服务的任务排队不是同一个东西。

### 4.5 第 7 节执行设置（03:609–616）

1. 7.1 现状表「执行 Agent 为…五个」行右列补：main 运行时含 DSH；DSH 按服务端启用情况显示在五个之后（审阅 C7），不写死隐藏。
2. 「思考控制按模型能力出现」行右列（03:616）改为：「main 已有：`GET /api/v1/agent-runtime/thinking`（`agent_runtime.py:14`）、#95 `POST /tasks/{id}/thinking-level`（`tasks.py:973`，`a1b9fcd`）；档位 `none`／`low`／`medium`／`high`（`thinking.py:50-56`）。」
3. 表下「思考行不显示」改为「思考行按 main 能力显示；能力接口失败时隐藏思考行」。
4. 7.3 补：电脑不在线时执行设置只读，切换操作禁用（需要电脑判断状态）。

### 4.6 第 8 节大文本（8.2，03:702）

状态图加：`判定` 先看 `large_text_mode`：`always_paste` → 直接粘贴；`auto_file` → **超过阈值且不止一行**才转文件，一行的长文本直接粘贴；`已转文件 → 输入框`：用户点「改回输入框」（审阅 C10）。

### 4.7 第 9 节语音

删除「系统模型下载中」「系统模型不可用」相关状态（或改名）：改为 `模型加载中 → 就绪`；`模型损坏 → 不可用（提示重新安装）`；加速路径（系统端侧识别）失败时回到内置模型，不进入不可用。录音不上传、不留文件。

### 4.8 第 11 节 GitHub 授权

1. 11.2 授权流程状态图改为账号级（`features.account_connectors` 打开）：`未连接 → 打开授权页（#83 得到 attempt_id）→ 等待回跳 → 查询结果（#84）→ 已连接／被拒绝／已过期／失败`；授权失效时收到 `connector_reauth` 通知，回到「需重新授权」；回跳只带 `connector`、`attempt`，App 比对内存中的 `attempt_id`，**不接触 `code`**。原设备级图保留为「过渡（开关关闭）」小节。
2. 11.5（03:857）标题去掉「待新增（提议）」以外的不确定语气，写成定案：账号服务加密托管，一次授权全设备可用。

### 4.9 第 18 节账号会话

1. 18.2 表（03:1296–1307）改为验证码流程（决定 D2，审阅 C3）：
   | 流程 | 状态序列 | 失败状态 | 设计稿 |
   |---|---|---|---|
   | 邮箱登录 | 不变 | 不变 | 47、81 |
   | 注册 | 查邮件状态（#7）→ 填写（邮箱、用户名、密码）→ 发送验证码（#5；邮件关闭时跳过）→ 输入验证码 → 提交（#6）→ 成功即登录 | 邮箱格式错误、用户名不可用、密码不符合规则、验证码错误或过期、频率限制、网络错误 | 48、49、62（补用户名字段：DS-01） |
   | 找回密码 | 填写邮箱 → 发送中（#8）→ 已发送（统一反馈）→ 冷却中 → 进入重置 | 频率限制、网络错误；**不存在**「邮箱未注册」 | 50 |
   | 重置密码 | 输入验证码与新密码 → 提交中（#9）→ 成功 → 回登录页 | 验证码错误或过期、两次不一致、不符合规则 | 51（改为验证码输入：DS-01） |
   | 修改密码 | 不变（#10，`POST /api/auth/password`，账号服务已有） | 不变 | 52 |
2. 03:1307 段改为：「注册、邮件状态、找回、重置已由 main 客户端调用（`Account.kt:237-283`，main `a1b9fcd`），为已存在接口；修改密码 #10（`POST /api/auth/password`）和注销 #11（`POST /api/auth/logout/token`）账号服务也已经有了。不做邮件链接，不做 App Links。密码规则、验证码位数、重发间隔以服务端为准。」删除「校验链接」「链接失效」状态。

### 4.10 第 20 节网络连接 → 加「20.1 电脑在线状态」

在第 20 节末尾新增 20.1：
```mermaid
stateDiagram-v2
    state "可以直连" as Direct
    state "电脑不在线" as DOffline
    state "未知" as DUnknown
    [*] --> DUnknown
    DUnknown --> Direct: #105 有 online 且 accepts_queue 的电脑
    DUnknown --> DOffline: #105 没有，或请求返回 503 device_offline
    Direct --> DOffline: 503 device_offline，或刷新 #105 后没有
    DOffline --> Direct: 刷新 #105 后有（前台、下拉刷新、拉到 queue_* 通知时刷新）
```
说明：「手机没网」看第 20 节，「电脑不在线」看本节，两者可以同时成立。指定了电脑时，「可以直连」只看那一台。电脑不在线时各功能怎么处理分五类（手机本地照常、账号服务照常、排队、留草稿、禁用），见 02 第 7.6 节和 04 第 19.1 节。

### 4.11 第 21 节助理实体

1. 21.1 主助理补：与桌面工作台「主助理」是同一个实体（审阅 C11）。
2. 21.2 项目助理（03:1368）把「是否能删除：需产品裁定」改为：「可以删除（M3，#96，`features.project_assistant_delete`）：`存在 → 删除中 → 已删除`；只删项目助理与关联关系，不删来源对话；删除失败回到存在并提示。」

### 4.12 新增第 23 节「任务排队状态机」（第 22 节之后）

依据账号服务方案 5.3。只适用于四类生成任务（`organize`、`create_doc`、`create_page`、`create_design`），对话消息不排队。

```mermaid
stateDiagram-v2
    state "提交中（本机）" as Local
    state "排队中" as Queued
    state "已领取" as Claimed
    state "执行中" as Running
    state "完成" as Succeeded
    state "失败" as Failed
    state "已取消" as Cancelled
    state "已过期" as Expired
    [*] --> Local
    Local --> Queued: 素材上传完成，#99 成功
    Local --> Local: 413／507／网络失败（素材和任务留在本机，不丢）
    Queued --> Claimed: 电脑领取（签租约）
    Queued --> Cancelled: 用户取消
    Queued --> Expired: 超过 24 小时
    Claimed --> Running: 电脑开始执行
    Claimed --> Expired: 超过 24 小时
    Claimed --> Queued: 租约超时或电脑交还（次数没用完、没过期）
    Running --> Queued: 租约超时或电脑交还（次数没用完、没过期）
    Running --> Succeeded: 电脑完成
    Running --> Failed: 电脑报失败，或次数用完
    Claimed --> Cancelled: 用户取消后电脑确认，或租约到期
    Running --> Cancelled: 用户取消后电脑确认，或租约到期
    Failed --> Queued: 用户重试（可重试、素材没过期、次数没用完）
```

| 状态 | 服务端值 | 界面 | 能做的操作 |
|---|---|---|---|
| 提交中（本机） | — | 「正在提交」；失败时显示原因和「重试提交」 | 重试提交、丢弃 |
| 排队中 | `queued` | 「电脑不在线，开机后自动处理」+「24 小时内开机才会处理」 | 取消 |
| 已领取 | `claimed` | 「电脑已上线，准备处理」 | 取消（显示「正在通知电脑停止」） |
| 执行中 | `running` | 「电脑正在处理」+ 阶段和进度 | 取消（同上） |
| 完成 | `succeeded` | 「已完成」，发 `queue_done` | 查看结果；电脑不在线时提示「电脑不在线，开机后可查看」 |
| 失败 | `failed` | 「没有完成」+ 原因 | 可重试时显示「重试」 |
| 已取消 | `cancelled` | 「已取消」（不通知） | — |
| 已过期 | `expired` | 「电脑 24 小时内没有上线，任务已过期」，发 `queue_expired` | 重新提交（新任务） |

不变式：账号服务从不执行任务、不调用模型；同一个 `client_operation_id` 只有一个任务；租约过期后电脑再交的结果一律拒收；取消不保证电脑上已经写入的内容会被撤回，以电脑的确认说明为准；结束状态不再变化（除了「失败 → 重试」）。

### 4.13 第 22 节状态词汇总

加「电脑不在线」「电脑不在线，开机后自动处理」「排队中」「已领取」「执行中」「已过期」「等电脑开机」「可以直连」；删除「校验链接」「链接失效」。

---
## 5. 文件 02_交互与动效.md

### 5.1 引用

1. 02:318 `tasks.py:777-795` → `tasks.py:840`（main `fae0571`；`a1b9fcd` 为 `:805`）。
2. 02:650 `tasks.py:1190-1219` → `tasks.py:1321`（main `fae0571`）。
3. 02:265 `backend/flux/schemas/api.py:93` → `schemas/api.py:95`（main `a1b9fcd`）。
4. 第 0.9 节表中属于 02 的其余行照表替换。

### 5.2 4.5 大文本自动转文件（02:251–265，审阅 C10）

1. 表第一行「一次粘贴的内容超过阈值」改为「一次粘贴的内容超过阈值**且不止一行**」；加一行「超过阈值但只有一行」→ 直接粘贴进输入框。
2. 加一行「改回输入框」：待发送区的长文本文件块提供「改回输入框」文字按钮；点按后移除该附件，把原文插回输入框光标处；若插回后超过服务端上限，发送时再提示。
3. 加一行「始终直接粘贴」：`me/input`「输入与语音」页的开关（账号偏好 `large_text_mode = always_paste`）；打开后粘贴不转文件，超过服务端上限时发送前提示「内容超过 {n} 字，请删减或改为文件」。
4. 「手动输入累计超过阈值」行：`always_paste` 时不显示提示。
5. 「与服务端现状的差异」段保留，过渡阈值 8000 可以保留（审阅 C10）。

### 5.3 7.5 离线态 → 拆成两部分

1. 现有 7.5 改名「7.5 手机没网」，表格保留；「保存创作编辑」行补：只是电脑不在线（手机有网）时按 7.6 处理（存在本机，电脑开机后保存）。
2. 新增 **7.6 电脑不在线**：
   - 判定：#105 没有可以直连的电脑（`online && accepts_queue`；指定了电脑时就看那台），或请求返回 503 `device_offline`（03 第 20.1 节）。
   - 提示条：位置同 7.5 的离线条；底 `color.warnbg`，`alert` 图标 +「电脑不在线」；点开后显示说明「整理和新建创作可以排队，电脑开机后自动处理；对话要等电脑开机后再发」。
   - 功能分五类（04 第 19.1 节）：
     | 功能 | 电脑不在线时 |
     |---|---|
     | 系统分享收素材、素材预览、网页提取（存成创作草稿）、已缓存创作的预览、轻量编辑（存本机草稿）、本地提醒、通知列表、语音转文字、草稿 | **照常**（手机本地） |
     | 电脑建的提醒到点通知、通知中心、连接器授权 | **照常**（账号服务） |
     | 素材整理、新建文档／交互页面／设计的生成 | **排队**：提示「电脑不在线，开机后自动处理」和「24 小时内开机才会处理」，用户确认后提交；进入排队状态页，可以取消 |
     | 普通单聊、主助理、项目助理发消息 | **不发送，不排队**：正文留在输入框，上方 `Note warn`「电脑不在线，消息已留在草稿，开机后再发送」 |
     | 停止这一轮、接着干、开副本、切换执行设置、密钥检查、订阅登录、审批 | **禁用**，按钮上方 `Note warn`「电脑开机后再试」 |
     | 对话历史 | 只读本机缓存，顶部写「显示的是上次同步的内容」 |
   - `features.offline_queue` 关闭时：「排队」那一类也只提示，不提交；**任何情况下都不能显示已发出或已完成**。
   - 恢复：刷新 #105 后有可以直连的电脑时，提示条变为「电脑已上线」，2 秒后收起。刷新时机：回到前台、下拉刷新、拉到 `queue_*` 通知。
   - 手机没网和电脑不在线同时成立时，只显示 7.5 的离线条；网络恢复后再判断电脑。

### 5.4 第 10 节逐模块

1. **10.1 `chat/home`**：设备列表用 #105；「全部设备」用 #106，离线电脑在筛选菜单里标「不在线」，不伪造它的对话；电脑不在线时显示 7.6 提示条，提示条上有「排队任务」入口（`me/queue`，有排队任务时才显示）（AC-CH-015）。02:877–880「登录后的设备选择」：「聚合接口为待新增（提议）」改为「#106」；最后一条改为：「没有任何电脑在线时，显示 7.6 提示条；对话记录仍可查看；消息要等电脑开机后再发（不排队）。」
2. **10.2 普通单聊**：发送路径加一行「电脑不在线」：不发送，正文留在输入框，显示 `Note warn`「电脑不在线，消息已留在草稿，开机后再发送」；触感 `REJECT`（03 第 4 节）。
3. **10.3／10.4 执行设置**：Agent 分段按服务端列表，DSH 启用时显示在五个之后；思考行按 main 能力显示，档位中文标签「不思考／低／中／高」；运行中切换思考档位调用 #95，下一轮生效，Toast「下一轮起生效」。电脑不在线时浮层只读。
4. **10.5 技能**：浮层底部加「管理技能」文字按钮 → `me/skills`（`features.skill_management` 打开时）。
5. **10.6 语音**（02:597–621）：前置条件第二项整段改为：「内置 Whisper 模型（随包，见 05 第 6 节），Android 8 起可用；首次使用不下载；断网可用；不上传录音。Android 12 起若系统端侧识别可用，可作为加速路径显示实时未定稿文字。」步骤 4「识别语言 `zh-CN`；开启部分结果」改为「内置模型：语言 `zh`；系统加速路径：`zh-CN`、开启部分结果」；步骤 5 补「只用内置模型时显示计时与『正在转写』」；步骤 8 改为「内置模型加载失败或文件损坏」→ 图 80，「重新尝试」只重新加载内置模型。
6. **10.7／10.8 助理**：主助理与桌面是同一个；电脑不在线时发给助理的消息留在草稿（同 10.2）；目标对话所在电脑不在线时目标操作禁用（AC-PA-021）；项目助理「更多」菜单加「删除项目助理」（M3，开关）：危险对话框「删除『{名称}』？关联的对话不会删除。」→ #96 → 回到助理切换弹层，Toast「已删除」。02:650 引用见 5.1。
7. **10.11 创作预览**（02:692）：补「画布原生绘制必须与 #44 返回的预览 HTML 一致，以 #44 为对照基准（审阅 C12）」；引用 `designs.py:159-164` 若第 0.9 节表有新号照表改。电脑不在线时，已缓存的创作照常预览；没缓存的显示图 61，正文「电脑不在线，开机后再打开。」10.12 轻量编辑：电脑不在线时「保存」把修改存成本机草稿，Toast「已存在本机，电脑开机后保存」，电脑在线后自动保存一次（冲突按原规则）。
8. **10.13 素材整理**（02:729–744；按账号服务方案 6.7）：「点『开始整理』」行补：没有可以直连的电脑时，弹出确认「电脑不在线，开机后自动处理。素材会在云端保存 24 小时，24 小时内开机才会处理。」→「加入排队」后逐个上传 #97（显示上传进度），再建任务 #99，原位替换为排队状态页（状态、阶段和进度、过期时间、「已用 X / 200 MB」、「取消」，失败时「重试」）。空间不足（413）提示「排队素材已满（200 MB），请等已排队的任务处理完，或取消一部分」；全站满（507）提示「云端排队空间已满，请稍后或打开电脑处理」，素材留在本机。直连时中转返回 503 或超时，自动改为排队（同一个 `client_operation_id`）。完成后收到通知或拉到结果时，原位替换为创作入口；电脑不在线时提示「开机后可查看」。「整理中按系统返回」行不变。
9. **10.14 浏览器**：提取在手机本地完成（P4），直接存成创作草稿，Toast「已存成创作草稿」；电脑在线后经 #36 保存到电脑。不调用 #49。
10. **10.16 连接器**：列表用 #107，详情 #108，断开 #109。GitHub 授权改为账号级：Custom Tabs 打开 #83 返回的授权页 → 回跳 `flux://connector-link` → #84 查询 → 已连接；App 不接触 `code`。首版要求重新授权一次（说明文字「GitHub 改为按账号授权，请重新授权一次，之后所有电脑都能用」）。
11. **10.18 提醒与通知**：补「推送通道在 Firebase 定下来之前关闭，靠拉取：前台每 60 秒、后台每 15 分钟；云端提醒写成本地闹钟；没有 GMS 的手机同样可用」；通知类型加排队完成、失败、过期，点开进入 `me/queue` 里的条目或结果。
12. **10.20 账号安全**（02:854）：「账号云修改密码接口（04，待新增：账号云接口不在参考仓库中）」改为「#10 `POST /api/auth/password`（账号服务已有，04 第 3.5 节）；带 `refresh_token`，只踢掉其他端」。
13. **10.21 登录与注册**（02:859–876）整表按验证码流程改（决定 D2，审阅 C3）：
    - 「点『登录』」行引用改为 `Account.kt:107-116`（不变）＋删去「接口定义需账号云确认」。
    - 「注册『注册并验证邮箱』」行：先读 #7 邮件状态；字段为邮箱、**用户名**、密码；邮件开启时调用 #5 发送验证码并前进到 `auth/verify-email`；邮件关闭时直接调用 #6（不带 `code`），成功即登录。
    - 「点『验证邮箱』」行：调用 #6（带 `code`），成功即登录进入 `chat/home`。
    - 「重新发送验证码」行：调用 #5。
    - 「找回密码『发送重置邮件』」→「发送验证码」：调用 #8；统一反馈；成功后前进到 `auth/reset`（带邮箱）。
    - 删除「从邮件链接进入 `auth/reset`」行；改为「`auth/reset` 输入验证码与新密码」→ #9；验证码错误或过期 → 图 62 样式。
    - 所有「（04，待新增）」改为「（04 第 3.5 节，已存在）」。
14. **新增 10.22 排队任务 `me/queue`**：顶部「已用 X / 200 MB」（#104）；列表按状态分组（排队中、处理中、已结束）；条目显示标题、类型、目标电脑、提交时间、状态、过期时间；「取消」对排队中、已领取、执行中都可用（后两种显示「正在通知电脑停止」，以服务端最终状态为准）；失败且可重试时显示「重试」（#103）；点「完成」进入结果；下拉刷新调用 #100；空态「没有排队的任务」。
15. **新增 10.23 技能管理 `me/skills`、`me/skills/{skillId}`** 与 **10.24 输入与语音 `me/input`**：交互按 01 新增页（第 6 节）编写；技能启用开关即时生效，失败回滚并 Toast；`me/input` 两个开关「长文本始终直接粘贴」与语音相关设置。

### 5.5 第 12 节索引（02:998 起）

表加行：`me/queue`（空态「没有排队的任务」；错误态「加载失败，点击重试」；离线显示缓存）、`me/skills`、`me/input`；「普通单聊」「主助理」「项目助理」三行的离线列补「电脑不在线：留草稿（7.6）」，「素材整理」行补「电脑不在线：排队（7.6）」，「创作预览」「创作编辑」行补「电脑不在线：缓存可看，编辑存本机（7.6）」；「登录与账号安全」行删去「链接失效」相关。

---
## 6. 文件 01_布局与组件尺寸.md

### 6.1 错字与引用

1. 01:1395 提示条「项目管家据此读取上下文」→「**项目助理**据此读取上下文」。
2. 01:1487 页头副标题「把片刻灵感，留成作品。」→「把片刻灵感，留成**创作**。」（用户可见词统一用「创作」）。
3. 01:2261 引用 `Account.kt:147-157` 改为 `Account.kt:324-332`（main `fae0571`），并按第 6.10 节改写整段。
4. 第 0.9 节表中属于 01 的其余行照表替换。

### 6.2 第 2 节字体（01:78–79；开发草稿已裁定，审阅 C14）

01:79 宋体一行改为：「Noto Serif SC（思源宋体）｜**把用到的字形做成子集打进 APK**，不用 Google 可下载字体（没有 GMS 的手机也能用）。子集范围与体积由 FE-01 定，计入 APK ≤ 150 MB；加载失败时回退 `FontFamily.Serif`，再回退无衬线。」删除「不把 20 MB 级完整字体打进 APK」以外与可下载字体有关的说明（这一句保留，说明为什么做子集）。

### 6.3 第 3 节颜色

开头补一句：「视觉方向『纸间』已确认，深浅两套；令牌唯一来源 `规范/设计令牌.json`。」把全文中「待定」「与黑白主题冲突」之类的说法改掉（`rg -n "纸间|黑白|待定" 01_布局与组件尺寸.md`）。

### 6.4 第 6 节组件

1. **6.2.6 `Segmented.Agent`**（01:445–456）：宽度行补「DSH（服务端启用时显示，排在五个之后）：文字宽 + 左右各 10 dp」；「不可用」行的括号改为「保证五个产品执行 Agent 始终可发现；DSH 只在服务端启用时出现，不写死隐藏」。
2. 思考档位分段（执行设置里的思考行）：选项文字改为「不思考／低／中／高」，按 main 返回的档位显示，模型不支持的档位不显示。
3. 新增组件 **`Note.ComputerOffline`**（提示条，同 7.5 离线条的尺寸与动效）：`alert` 14 dp +「电脑不在线」；右侧可选 `Button.Text`「排队任务」→ `me/queue`。
4. 新增组件 **`Card.QueueTask`**：满宽 × 88；左侧类型图标（`doc`／`page`／`design`／`organize`）24；标题 `type.title.s` 单行省略；第二行 `type.caption` `color.secondary`「{状态} · {目标电脑或『任意电脑』} · {提交时间}」；进度条（执行中时）高 3 dp `color.accent`；右侧 `Button.Text`「取消」或「重试」。状态文字颜色：排队中 `color.warn`，执行中 `color.accent`，完成 `color.success`，失败、已过期 `color.error`，已取消 `color.secondary`。
5. 大文本文件块（7.3「待发送区」里的长文本附件）加 `Button.Text`「改回输入框」（审阅 C10）。

### 6.5 第 7 节页面

1. **7.1 `chat/home`**：在助理入口卡上方加 `Note.ComputerOffline`（电脑不在线时显示，内容下推）；「全部设备」筛选菜单里离线电脑标「不在线」。
2. **7.3 普通单聊**：输入区上方加「电脑不在线」状态：`Note warn`「电脑不在线，消息已留在草稿，开机后再发送」，发送按钮禁用并显示 `color.disabled`；语音状态图 80 的文案改为内置模型（「本机语音模型没有加载成功，请重新安装 App」），删除「下载系统语音模型」相关文字。
3. **7.5／7.6 助理**：同 7.3 的「电脑不在线」状态；7.6 项目助理「更多」菜单加「删除项目助理」（`color.error` 文字，M3，开关）。目标对话卡在 `device_offline` 时状态行写「电脑不在线」，三个目标操作按钮禁用。
4. **7.10 执行设置浮层**：Agent 分段按 6.4 第 1 条；思考行按 6.4 第 2 条；电脑不在线时整个浮层只读，底部 `Note warn`「电脑开机后再切换」。浮层「技能」入口旁加「管理技能」→ `me/skills`（开关打开时）。
5. **7.14 `create/home`**：电脑不在线时页头下方显示 `Note.ComputerOffline`；排队中的生成任务在列表顶部以 `Card.QueueTask` 显示。
6. **7.15–7.20 创作预览与编辑**：没缓存的内容在电脑不在线时显示图 61，正文「电脑不在线，开机后再打开。」；编辑页「保存」在电脑不在线时文字改为「存在本机」，保存后 Toast「已存在本机，电脑开机后保存」。
7. **7.22 `organize/generate`**：**01:1690 说明文字**「整理会在手机闭环完成，」「不要求电脑在线或打开桌面端。」改为：「整理在你的电脑上完成。」「电脑不在线时会排队，开机后自动处理。」电脑不在线时「开始整理」按钮文字改为「加入排队」，按钮上方 `type.meta` `color.warn`「素材会在云端保存 24 小时，24 小时内开机才会处理。」
8. **7.23 `organize/progress/{jobId}`**：加排队状态：标题「等电脑开机，」「再整理成一页。」；阶段卡上方加状态行（排队中／已领取／执行中，过期时间）；吸底按钮「取消排队」（次）；页底 `type.meta`「已用 X / 200 MB」。
9. **7.25 `browser/extract`**：提取结果说明改为「提取在手机上完成，存成创作草稿」；不依赖电脑。
10. **7.31–7.34 连接器**：7.32 GitHub 说明页文案改为「GitHub 按 Flux 账号授权，一次授权，所有电脑都能用。首次需要重新授权一次。」；7.34 成功页「已连接到 {当前设备名}」改为「已连接到你的 Flux 账号」。
11. **7.42 `me/notifications`**：**01:2167 提示条**「提醒在对话中设置」/「手机即可查看与处理，不以桌面端在线为前提。」改为「提醒在对话中设置」/「电脑关机时，提醒也会按时到。」列表条目类型加「排队任务完成／失败／过期」，图标 `check`／`alert`／`clock`。
12. **7.43 提醒详情**：**01:2179 说明**「提醒在手机与账号服务内闭环，」「无需桌面端保持运行。」改为「提醒由账号服务按时发出，」「电脑关机时也会到。」
13. **7.45 `me/appearance`**：如果放了大文本或语音设置，移到新页 `me/input`；本页只留外观。
14. **7.47 `me/security/password`**：说明补「保存后其他设备会退出登录，这台手机保持登录」。
15. **新增页面**（放在 7.53 之后，编号续写 7.54–7.57，每页给出元素表，尺寸按 6.4 组件和相邻页面的样式写；DS-01 补设计稿前标注「按规格实现，无设计基准」）：
    - **7.54 `me/queue` 排队任务**：页头「排队任务」，副标题「电脑开机后自动处理」；顶部 `type.meta`「已用 X / 200 MB」；分组标题「排队中」「处理中」「已结束」；条目 `Card.QueueTask`；空态插画 `clock` +「没有排队的任务」。
    - **7.55 `me/skills` 技能管理**：页头「技能」；列表行（名称、来源、启用开关）；行点开进入 7.56。
    - **7.56 `me/skills/{skillId}` 技能详情**：名称、说明、来源、启用开关、`Button.Secondary`「移除技能」（危险确认）。
    - **7.57 `me/input` 输入与语音**：开关「长文本始终直接粘贴」（说明「关闭时，超过 {阈值} 字且不止一行的内容会转成文件」）；语音：说明「语音在这台手机上转成文字，不上传录音」，以及内置模型版本（只读）。
    - `me/home`（7.27）的列表加「排队任务」「技能」「输入与语音」三项入口。

### 6.6 第 7.49–7.53 节登录与注册（决定 D2，审阅 C3）

1. **7.49 `auth/login`**：**01:2261** 段改为：「首版登录页不放『使用 GitHub 登录』（已裁定，审阅第 1 节第 2 项）；`flux://auth` 深链解析保留。」删除「保留时在注册入口下方 24 dp 放…」。
2. **7.50 `auth/register`**：在「邮箱」和「设置密码」之间加「用户名」`Field`（标签基线 `T+415`，后面元素整体下移 105 dp；DS-01 补图）；注册按钮文字：邮件服务开启时「注册并验证邮箱」，关闭时「注册」；脚注只在邮件服务开启时显示。
3. **7.51 `auth/verify-email`**：说明保留「验证码已发送到 {邮箱}」；「重新发送」调用发送验证码接口；删除任何「点邮件里的链接」的文字。
4. **7.52 `auth/forgot`**：说明「输入注册邮箱，我们会发送密码重置指引。」改为「输入注册邮箱，我们会发送验证码。」；按钮「发送重置邮件」改为「发送验证码」；提示条改为「收不到验证码？」/「如果该邮箱已注册，验证码会发到邮箱；也可以检查垃圾邮件。」；说明「请不要向他人提供邮件中的重置链接。」改为「请不要把验证码告诉别人。」；发送成功后前进到 `auth/reset`。
5. **7.53 `auth/reset`**：说明「从有效的密码重置邮件进入此页。」改为「验证码已发送到 {邮箱}」；在「新密码」上方加 `OtpBoxes`「验证码」（后面元素下移，DS-01 补图）；提示条改为「验证码错误或过期？」/「回到上一步重新发送验证码。」；「重新申请重置邮件」改为「重新发送验证码」。

### 6.7 第 9 节设计稿覆盖核对

9.1 差异汇总加行：图 47（不放 GitHub 登录）、图 48（加用户名）、图 50、51（验证码流程）、图 05（DSH、思考档位文字）、图 68（排队状态）、图 22（说明文字改写）、图 42、43（提示条文字改写）；新页 7.54–7.57「按规格实现，无设计基准」，由 DS-01 补图。

### 6.8 01 自查

`rg -n "闭环|不要求电脑|无需桌面|不以桌面|项目管家|作品|重置邮件|重置链接|GitHub 登录|googlefonts" 01_布局与组件尺寸.md`：只剩「不做」的说明。

---
## 7. 文件 00_总览与导航.md

### 7.1 头部与第 1 节

1. 00:3「『纸间』视觉方案」后补「（已确认，深浅两套；令牌以 `规范/设计令牌.json` 为准）」。
2. 00:23（B3）引用 `backend/flux/api/v1/__init__.py:40` 改为 `:44`（main `a1b9fcd`）／`:50`（main `fae0571`）。
3. **1.3 不实现的内容**（00:63–73）「现有实现中存在、本次设计未覆盖、需产品裁定的入口」：标题改为「…已裁定的入口」，引言「在产品裁定前，App 新版本不展示入口」改为「已裁定（2026-12-02）：App 新版本不展示下列入口」；表的「建议」列改为「裁定」，内容按审阅第 1 节第 3、4 项（套餐用量与价目表、长期记忆管理不展示）写；其余三行不变。
4. 1.1 后面加 **B6**：「首版没有云端 Agent，账号服务不调用模型。电脑关机时：不需要模型的功能在手机本地照常可用；整理和新建创作的生成排队，开机后自动处理；对话如实显示『电脑不在线』，消息留在草稿。界面不能说『不需要电脑』或『已在云端完成』。」（决定 E、F；详见 04 第 19 节）

### 7.2 第 2 节信息架构

1. **00:127**「账号卡片与**七**个管理入口」→「账号卡片与**六**个管理入口」（列出的正好六个，错字）。再补一句：「修订后另加『排队任务』『技能』（`features.skill_management` 打开时）『输入与语音』三个入口，共九个（01 第 7.54–7.57 节）。」
2. 00:126 创作行「作品卡片」→「创作卡片」（B4）。
3. 2.1 顶层结构图（00:79–120）「我的」分支下加 `me/queue`、`me/skills`、`me/skills/{skillId}`、`me/input`。

### 7.3 第 3、4 节页面树与路由表

1. 第 3 节页面树：「我的」下加四个新页；3.2 设计稿覆盖核对加一句「7.54–7.57 四页暂无设计稿，按规格实现（DS-01 补图）」。
2. **4.3 二级及以下页面**加四行：
   | 路由名 | 设计稿 | 参数 | 入口 | 返回行为 | 底栏 | 需要登录 |
   |---|---|---|---|---|---|---|
   | `me/queue` | 无（规格决定） | 无 | `me/home`「排队任务」；`Note.ComputerOffline`「排队任务」；`queue_*` 通知 | 回来源页 | 不显示 | 是 |
   | `me/skills` | 无（规格决定） | 无 | `me/home`「技能」；执行设置浮层「管理技能」 | 回来源页 | 不显示 | 是 |
   | `me/skills/{skillId}` | 无（规格决定） | `skillId` | `me/skills` 列表 | 回 `me/skills` | 不显示 | 是 |
   | `me/input` | 无（规格决定） | 无 | `me/home`「输入与语音」 | 回 `me/home` | 不显示 | 是 |
3. 登录与账号安全表（00:352–358）：
   - `auth/register` 行补「字段：邮箱、用户名、密码」。
   - `auth/verify-email` 参数改为「`email`（用于展示和重新发送验证码，不作为身份凭据）」。
   - `auth/forgot` 行「入口」不变；补「发送验证码成功后前进到 `auth/reset`」。
   - **`auth/reset` 行**：参数改为「`email`（只用于展示和提交，验证码和新密码只在内存）」；入口改为「`auth/forgot` 发送验证码成功」；删掉「重置邮件链接（深链）」；返回行为不变。
4. 路由总数改为 **52**（一级 3、二级及以下 49）；全文 `rg -n "48 个|48（"` 同步。

### 7.4 第 6 节与后端概念的映射（00:442–466）

1. 「执行 Agent」行补：「DSH 按服务端是否启用来显示（审阅 C7）」。
2. **「思考控制」行（00:450）**：「参考仓库没有思考强度参数｜待新增（提议）」改为「main 已有：`GET /api/v1/agent-runtime/thinking`（`api/v1/agent_runtime.py:14`）、`POST /api/v1/tasks/{id}/thinking-level`（`tasks.py:973`，main `a1b9fcd`）；档位 `none`／`low`／`medium`／`high`（`thinking.py:50-56`）｜已存在（main）」。
3. 「主助理」行补：「与桌面 Web 工作台的主助理（main `apps/web-dashboard/src/pages/AssistantPage.tsx`）是同一个实体（审阅 C11）」。
4. 「项目助理」行补：「可以删除（M3，04 #96）」。
5. 「素材整理进行中」行补：「电脑不在线时进入账号服务的任务排队（04 第 19.4 节）」。
6. 「浏览器提取到创作」行改为：「首版在手机本地提取，存成创作草稿（P4）；#49 首版不调用｜规格决定」。
7. 「提醒与通知列表」行：「不存在｜待新增（提议）」改为「由账号服务提供（04 第 14 节，`/api/app/notifications…`）｜待新增（提议）」。
8. 「GitHub 账号级授权」行：改为「由账号服务按 Flux 账号托管（04 第 13.6 节，`/api/app/connectors/{id}`）；App 不接触 `code`｜待新增（提议）」。
9. 加三行：
   | 产品概念 | 后端现状 | 状态 |
   |---|---|---|
   | 电脑在线判定 | 账号服务 #105 `online`、`accepts_queue`（04 第 19.2 节） | 待新增（提议） |
   | 任务排队 | 账号服务 #97–#104，电脑由 `queue_worker.py` 领取（04 第 19.4 节；账号服务方案第 5、8 节） | 待新增（提议） |
   | 注册、找回、改密码、注销 | 账号服务 `/api/auth/*`（04 第 3.5、3.6 节） | 已存在 |

### 7.5 第 7 节深链

1. 7.1 第 5 条（00:475）补：「账号级连接器授权回跳不带 `code`（只带 `attempt`），授权码由账号服务在服务端处理。」
2. **7.2 深链清单**（00:477–492）：
   - `flux://github-link?...` 行：状态写「已存在（过渡期专用：`features.account_connectors` 关闭时）」。
   - 加一行：`flux://connector-link?connector={connectorId}&attempt={attemptId}`｜`me/connectors/github/waiting` → 查询 #84 后替换为结果页｜`connector`、`attempt`（与内存里的值比对）｜是｜待新增（提议）｜账号级连接器授权回跳（04 第 13.6 节）。
   - 加一行：`flux://queue/{taskId}`｜`me/queue`，定位到该条目｜`taskId`｜是｜待新增（提议）｜排队任务完成、失败、过期通知。
   - **删除最后两行**（`https://flux.qiuli55.top/app/reset?token=` 与 `/app/verify?code=`），在表下写一句：「不做邮件链接，也不做 Android App Links：注册和找回都用邮箱验证码（决定 D2），不需要 `/.well-known/assetlinks.json`。」
3. 7.3 系统分享（00:496–507）：「多个内容」行补「排队整理时同样最多 5 份（账号服务每任务上限）」；第 3 条补「排队素材单个也是 50 MB 上限」。
4. **7.4 系统通知点击**（00:509）：开头「推送为待新增（提议），参考仓库没有推送实现」改为「推送由账号服务发出（04 第 15 节）；Firebase 项目定下来之前推送通道关闭，App 靠拉取发现新通知，点按规则相同」。点击路由表加 `queue_done`／`queue_failed`／`queue_expired` → `me/queue`（完成时直接进结果；电脑不在线时结果页提示「电脑不在线，开机后可查看」）。

### 7.6 00 自查

`rg -n "七个|作品|app/reset|app/verify|assetlinks|没有思考|闭环|不要求电脑" 00_总览与导航.md`：只剩「不做」的说明。

---
## 8. 文件 06_验收清单.md

规则：已有编号不改、不重排；改写的用例保留编号和优先级（除非下面写明）；新增的 26 条按第 0.5 节编号写，格式和相邻用例一样（标题行 + 前置／操作／预期／依据）。改完后 `rg -c '^- \[ \] \*\*AC-[A-Z0-9]+-[0-9]{3}\*\*' 06_验收清单.md` 应为 **481**。

### 8.1 第 0 节

1. 0.1 或文首计数（如有「455」「456」）改为 481，注明「修订前 455，本次新增 26」。
2. **0.2 测试矩阵**加一台**没有 GMS 的手机**（国内厂商机型，用于 AC-NTF-013），并写明基准设备：用户的 USB 手机（中端）+ 一台 API 26 设备（低端）。
3. **0.3 测试数据**加：一台**可以随时关机的测试电脑**（已登录同一账号、桌面开关「允许处理手机排队任务」打开）；账号服务测试环境（推送通道 `none`）；一个排队空间接近 200 MB 的测试账号。

### 8.2 改写已有用例

| 用例 | 改写要点 |
|---|---|
| AC-G-008（06:106） | 预期补「服务端启用 DSH 时，DSH 显示在五项之后；未启用时不显示」；依据加 04 第 5.1 节 `dsh` 行。 |
| AC-NAV-013（06:316） | 标题改为「连接器授权回跳 attempt 不一致」；操作改为用 `flux://connector-link?connector=github&attempt=B` 打开（等待页持有 attempt A）；预期不变（不发请求，状态不变）；补「回跳带 `code` 参数时直接忽略」。依据加 04 第 13.6 节。过渡期的 `flux://github-link` state 校验写成本条的第二个预期。 |
| AC-CH-008（06:382） | 「离线设备显示缓存与提示」改为「离线电脑显示缓存和『电脑不在线』提示条；全部设备视图里离线电脑来自 #106 的 `unavailable_devices`，不伪造对话」。 |
| AC-VO-002（06:789） | 前置改为「已授权」（去掉「端侧识别可用」）；预期分两种：只用内置模型时录音中显示计时与「正在转写」，停止后写入文字；系统加速路径可用时实时显示未定稿文字。其余不变。 |
| AC-VO-007（06:815） | 标题改为「内置模型加载失败（图 80）」；前置改为「模型文件被破坏（测试构建注入）」；预期「显示图 80，提示重新安装；不调用 `createSpeechRecognizer`；不上传录音」。API 26–30 设备**可以正常转写**的要求写进 AC-VO-011。 |
| AC-VO-008（06:820） | 标题改为「系统端侧识别不可用时回到内置模型」；前置 API 33+、`zh-CN` 系统模型未安装；预期「直接用内置模型转写，不弹系统模型下载界面」；优先级保持 P2。 |
| AC-CON-008（06:1332） | 前置改为「`features.account_connectors` 打开，GitHub 已账号级授权」；预期「图 35 显示『已连接到你的 Flux 账号』，另一台电脑上的执行也能用 GitHub」；开关关闭时的旧预期（「已连接到 {当前设备名}」）作为第二个预期保留。 |
| AC-AU-007（06:1565） | 标签「待新增 #5」改为「#5、#6、#7」；操作加「用户名」；预期加「邮件服务关闭（#7 `enabled=false`）时直接注册并登录，不进验证页」。 |
| AC-AU-008（06:1570） | 标签改为「#5、#6」；「格数按服务端 `code_length`」改为「格数按 01 第 7.51 节（服务端不返回位数时用默认 6 位，待 CL-01 确认）」；其余不变。 |
| AC-AU-009（06:1575） | 标签改为「#8」，状态「已存在」；预期加「发送成功后前进到重置页」。 |
| AC-AU-010（06:1580） | 整条改为验证码流程：操作「输入错误验证码；输入正确验证码和新密码」；预期「错误时提示『验证码错误或过期』；成功后进入登录页并提示『密码已重置，请用新密码登录』；验证码和新密码不写日志」；删除邮件链接、`token` 相关内容；依据改为 01 第 7.53 节、04 第 3.5 节。 |
| AC-API-005（06:1619） | 地址改为 `{cloud}/api/app/devices/dv_1/p/api/v1/...`；判定中转的条件写成「含 `/api/app/devices/` 或 `/api/devices/`」；设备列表来自 #105。 |
| AC-API-008（06:1635） | 预期改为「读请求在续期后重发一次；**写请求里只有发送消息**带同一幂等键重发一次，其他写请求不自动重发、进入『待核对』」；其余不变。 |
| AC-API-020（06:1667） | 「94 条」改为「110 条」；「#91 `POST {cloud}/api/reminders` 不由 App 发出」改为「#91（`/api/app/device/{id}/reminders`）、所有 `/api/app/device/*` 不由 App 发出」；第 17 节路径列表加 `/automations`、`/file-library`、`/agent-capabilities`、`/desktop/*`、`/auth/web-session`；补「首版不调用 #49」。 |
| AC-API-022（06:1677） | 「55 个」「55 份」改为「63 个」「63 份」。 |
| AC-API-023（06:1682） | 「39 个」改为「47 个」；补「账号服务的 27 个新接口另外检查路径在 `/api/app/*`、五段式信封（AC-API-058）」。 |
| AC-PERF-040（06:2299） | 操作改为「对 `release` **APK** 运行 `apkanalyzer apk file-size`」（交付物是 APK，不是 AAB）；预期改为「APK ≤ 150 MB（**硬上限**，CI 检查，不属于只跟踪的阈值）；内置 Whisper `ggml-base-q5_1` 约 57 MB；只含 `arm64-v8a`；Noto Serif SC 以子集打包（不用可下载字体）；没有 `material-icons-extended`；SQLCipher 增量约 3–4 MB」；删除「单一 ABI 下载体积不超过 20 MB」；依据加 05 第 6.1 节、07 第 5.7 节第 4 项。 |
| AC-BAN-005（06:2448） | 加一句说明：「显示 DSH（AC-EX-016）只读执行目录，不调用 `/dsh/*`。」 |
| AC-BAN-030（06:2495） | 预期补「内置 Whisper 只在内存里处理 `AudioRecord` 数据，不写文件、不上网」；「端侧不可用时不回退到联网识别器」保留。 |

另外：`rg -n "邮件链接|重置链接|app/reset|app/verify|token_invalid|闭环|不要求电脑|常驻创作库"`，逐条按决定 D2、E 改写。

### 8.3 新增用例（26 条，全文）

把下面的用例放到对应小节末尾（编号已在第 0.5 节分配好）。每条的「依据」按下面写。

1. **AC-G-053**〔P0｜双〕能分发的包只用官方证书签名（1.5）
   - 操作：对 release APK 运行 `apksigner verify --print-certs`；删掉 keystore 后再构建 release。
   - 预期：证书 SHA-256 为 `ec560d8d7ae3a15cc06c876a339e8e7e6190d37aca744e105a839710ba470c05`；没有 keystore 时构建失败，不回落 debug 签名；构建日志里没有口令。
   - 依据：07 FE-00、FE-20、第 5.7 节。
2. **AC-CH-015**〔P0｜双〕电脑不在线时的一级页提示（3）
   - 前置：测试电脑关机。
   - 预期：`chat/home` 显示「电脑不在线」提示条；有排队任务时提示条上有「排队任务」入口，点进 `me/queue`；历史对话照常可看（缓存）。
   - 依据：02 第 7.6 节；01 第 7.1 节。
3. **AC-TH-018**〔P0｜双〕电脑不在线时发消息（4.1）
   - 前置：测试电脑关机；打开一个已有对话。
   - 操作：输入文字点发送；再让电脑在请求途中断开。
   - 预期：消息没有发出，正文留在输入框，显示「电脑不在线，消息已留在草稿，开机后再发送」；不显示「已发出」，不创建排队任务；中转返回 503 时同样处理。
   - 依据：03 第 4 节；04 第 6.5 节；第 0.3 节 F5。
4. **AC-EX-016**〔P1｜双〕DSH 按服务端显示（5）
   - 操作：服务端分别启用、停用 DSH，打开执行设置。
   - 预期：启用时 DSH 显示在五个之后；停用时不显示；五个产品执行 Agent 始终显示。
   - 依据：04 第 5.1 节；审阅 C7。
5. **AC-EX-017**〔P0｜双〕思考档位沿用 main（5）
   - 操作：选一个支持思考的模型；运行中把档位从「中」改为「高」。
   - 预期：档位来自 `GET /agent-runtime/thinking`（经 #14），文字为「不思考／低／中／高」；新建对话带 `thinking_level`；运行中切换调用 #95，提示「下一轮起生效」。
   - 依据：04 第 5.3、6.8 节。
6. **AC-IN-016**〔P1｜双〕大文本三条规则（6）
   - 操作：粘贴一段超过阈值的单行文本；粘贴一段超过阈值的多行文本，再点「改回输入框」；在 `me/input` 打开「长文本始终直接粘贴」后再粘贴多行长文本。
   - 预期：单行不转文件；多行转成文件，「改回输入框」后原文回到输入框；打开开关后直接粘贴，超过服务端上限时发送前提示。
   - 依据：02 第 4.5 节；审阅 C10。
7. **AC-VO-011**〔P0｜双〕内置 Whisper 模型（7）
   - 前置：API 26 设备，飞行模式；首次安装后第一次使用语音。
   - 预期：不下载任何模型，直接可以转写中文；不产生音频文件，没有网络请求。
   - 依据：05 第 6 节；审阅 C4。
8. **AC-AS-010**〔P0｜双〕主助理和桌面是同一个（8.1）
   - 操作：在桌面工作台主助理页发一条消息，再在手机打开主助理；关掉电脑后在手机给主助理发消息。
   - 预期：手机上看到同一段对话；电脑关机时消息留在草稿，显示「电脑不在线」，不排队。
   - 依据：04 第 10.0 节；审阅 C11。
9. **AC-ST-008**〔P1｜双〕子任务等电脑（8.2）
   - 前置：主助理有一个运行在测试电脑上的子任务；关掉电脑。
   - 预期：子任务卡显示「等电脑开机」；电脑开机后回到原状态。
   - 依据：03 第 6.2 节。
10. **AC-PA-021**〔P0｜双〕目标对话所在电脑不在线（8.3）
    - 前置：项目助理的目标对话在测试电脑上；关掉电脑。
    - 预期：目标卡状态行显示「电脑不在线」；「接着干」「开副本」「先停止」都禁用并说明原因；「读历史」可以看缓存。
    - 依据：04 第 10.4 节；03 第 3.1 节。
11. **AC-PA-022**〔P2｜双〕删除项目助理（8.3）
    - 前置：`features.project_assistant_delete` 打开。
    - 操作：在项目助理「更多」里删除，确认。
    - 预期：项目助理从列表消失；来源对话仍在「对话」里；重复删除不报错（404 按已删除处理）；开关关闭时没有入口。
    - 依据：04 第 10.3 节 #96；03 第 21.2 节。
12. **AC-CR-034**〔P1｜双〕原生画布与 #44 对照（9）
    - 操作：对 5 个设计稿，比较原生渲染截图和 #44 预览 HTML 的截图。
    - 预期：元素位置、文字、颜色一致（差异在 QA-04 的容差内）。
    - 依据：04 第 8.9 节；审阅 C12。
13. **AC-CR-050**〔P0｜双〕电脑关机时的创作（9）
    - 前置：手机已缓存一份文档；关掉电脑。
    - 操作：打开文档预览；做一次轻量编辑并保存；新建一份需要生成的文档。
    - 预期：预览正常；保存提示「已存在本机，电脑开机后保存」，开机后自动保存成功；新建生成进入排队（`create_doc`），显示「电脑不在线，开机后自动处理」。
    - 依据：04 第 8 节开头、第 19.4 节；02 第 7.6 节。
14. **AC-OR-009**〔P0｜双〕电脑关机时整理排队（10）
    - 前置：关掉电脑；`features.offline_queue` 打开。
    - 操作：分享两份素材，选整理为文档，「加入排队」；之后打开电脑。
    - 预期：素材上传后进入排队状态页（排队中、过期时间、「已用 X / 200 MB」）；电脑开机后自动领取执行；完成后收到通知（推送关闭时靠拉取，15 分钟内），点开进入生成的文档。
    - 依据：04 第 9.1、19.4 节；账号服务方案 6.7。
15. **AC-BR-012**〔P0｜双〕网页提取在手机本地完成（11）
    - 前置：关掉电脑。
    - 操作：在内置浏览器打开文章页，提取到创作。
    - 预期：提取成功，存成创作草稿；没有请求 #49；电脑开机后草稿保存到电脑。
    - 依据：04 第 9.2 节；第 0.3 节 F4。
16. **AC-ME-005**〔P0｜双〕排队任务页（12.1）
    - 操作：建三个排队任务；取消排队中的一个；让另一个在执行中取消；让第三个失败后重试。
    - 预期：列表按状态分组，显示「已用 X / 200 MB」；排队中的取消后立即变为「已取消」；执行中的显示「正在通知电脑停止」，最终为「已取消」；失败的可以重试，回到排队中。
    - 依据：02 第 10.22 节；03 第 23 节。
17. **AC-CON-018**〔P0｜双〕GitHub 账号级授权（12.3）
    - 操作：在连接器里授权 GitHub；在另一台电脑上让执行 Agent 访问 GitHub。
    - 预期：回跳只带 `connector`、`attempt`，App 不发送任何 `code`；#84 返回已连接；另一台电脑不需要再授权。
    - 依据：04 第 13.6 节；审阅 C9。
18. **AC-NTF-012**〔P0｜双〕电脑关机时提醒照常到（12.5）
    - 前置：在电脑上让助理设一个 10 分钟后的提醒；然后关掉电脑。
    - 预期：到点收到提醒（推送关闭时由本地闹钟提醒，闹钟来自 #110）。
    - 依据：04 第 14.5 节；05 第 11 节。
19. **AC-NTF-013**〔P0｜双〕没有推送时的兜底（12.5）
    - 前置：账号服务推送通道 `none`，或使用没有 GMS 的手机。
    - 预期：App 在前台时 60 秒内看到新通知；在后台时 15 分钟内收到本地通知；提醒按时响。
    - 依据：04 第 15 节；05 第 11.3 节。
20. **AC-NTF-014**〔P0｜双〕排队任务的通知（12.5）
    - 操作：让排队任务分别完成、失败、过期（测试环境把过期时间调短）、取消。
    - 预期：前三种各收到一条通知（`queue_done`／`queue_failed`／`queue_expired`），点开进入对应条目或结果；取消不通知；电脑在线直连完成的整理不通知。
    - 依据：04 第 14.1 节；第 0.3 节 F2。
21. **AC-API-047**〔P1｜双〕设备在线判定与聚合（14.3）
    - 预期：#105 每项有 `online`、`accepts_queue`、`last_queue_poll_at`；电脑关闭「允许处理手机排队任务」后不算可以直连；#106 中离线电脑出现在 `metadata.unavailable_devices`，没有伪造的对话。
    - 依据：04 第 19.2 节。
22. **AC-API-048**〔P1｜双〕#95 切换思考档位（14.3）
    - 预期：请求体是 main 的枚举值；运行中调用成功，下一轮生效；模型不支持时返回错误，界面回到原档位。
    - 依据：04 第 6.8 节。
23. **AC-API-049**〔P0｜双〕排队接口契约（14.3）
    - 预期：#97–#104 都是五段式信封；同一 `client_operation_id` 重复提交返回同一任务，参数不同返回 409；单文件超过 50 MB 返回 413 `file_too_large`；超过每人 200 MB 返回 413 `queue_quota_exceeded`；全站满返回 507，App 把素材留在本机；每任务最多 5 份素材；24 小时后素材被删，任务过期。
    - 依据：04 第 19.4 节；账号服务方案第 5 节。
24. **AC-API-057**〔P0｜双〕新中转（14.4）
    - 预期：`Idempotency-Key`、`X-Request-Id` 透传到电脑；没带 `X-Request-Id` 时响应头里有服务端生成的值；电脑离线返回 503 `device_offline`；整理直连返回 503 后改为排队，`client_operation_id` 不变，电脑最终只生成一份结果。
    - 依据：04 第 1.1 节第 3 条、第 19.2 节。
25. **AC-API-058**〔P0｜双〕账号服务新接口的形式（14.4）
    - 预期：04 中标为账号服务待新增的 27 个接口路径都以 `/api/app/` 开头，响应都是五段式信封；别的账号的资源返回 404。
    - 依据：第 0.3 节 C1；04 第 1.4 节。
26. **AC-BAN-023**〔P0｜双〕不假装完成，账号服务不调用模型（19.4）
    - 预期：电脑关机时，任何界面都不显示消息「已发出」、任务「已完成」，除非服务端状态确实如此；账号服务代码和配置里没有任何模型调用、没有模型密钥（SR-02 检查）。
    - 依据：第 0.3 节 E；04 第 19.1 节。

### 8.4 小节计数

每个小节末尾或第 0 节若有「本节 n 条」之类的计数，跟着改。07 第 9 节的分配（1–13 节 306、API 46、BAN 22、合计 481）以这里新增后的实际条数为准，数完再写。

---
## 9. 文件 README.md

README 是设计交付的说明，大部分内容不动。只改下面这些地方。

1. **README:1–5**：标题不变；第 5 行引言末尾补一句：「2026-12-02：视觉方向『纸间』（深浅两套）已确认，落地规格见文末『落地规格索引』。」
2. **README:13**「入口、动作、状态转移、返回位置和手机闭环」→「入口、动作、状态转移、返回位置，以及电脑不在线时的处理」。（`交互与状态说明.md` 本身不在这次修订范围内，见第 10 节「范围外」。）
3. **第 4 节「字体」**（README:133–139）第二条补：「落地时宋体以子集打进安装包，不依赖 Google 可下载字体（07 第 5.6.4 节）。」
4. **第 7 节标题**（README:183）「内置浏览器、语音与手机闭环」→「内置浏览器、语音与电脑不在线时」。
5. **README:188** 大文本一条补：「超过约 1 万字**且不止一行**才转；转成的文件可以改回输入框；『我的 › 输入与语音』可以设为始终直接粘贴。」
6. **README:189** 语音一条改为：「语音由**随安装包内置的 Whisper 模型**在手机上转写，首次使用不下载，断网可用，不上传录音；转写后的文字由用户确认再发送。模型加载失败时回到文字输入。」（删去「本机识别不可用」的说法。）
7. **README:190** 整条改为（决定 E、F）：「首版没有云端 Agent，账号服务不调用模型。电脑关机时：导入素材、网页提取（存成创作草稿）、已缓存创作的预览和轻量编辑、提醒、通知照常可用；素材整理和新建创作的生成会排队，显示『电脑不在线，开机后自动处理』，电脑 24 小时内开机就会自动处理，完成后通知，可以查看状态和取消；对话和助理消息不排队，如实显示『电脑不在线』，消息留在草稿。不用假『云端已完成』遮掩。」
8. **第 8 节**（README:192–198）第一段后补：「注册和找回密码用邮箱验证码，不用邮件链接；注册需要填写用户名。登录页不放 GitHub 登录，GitHub 在『连接器』里按账号授权。」
9. **第 10 节目录树**（README:218–238）加几行：
   ```text
   ├── 产品审阅-2026-12-02.md           产品审阅
   ├── REVISION_BRIEF_2026-12-02.md     规格修订指令
   ├── 账号服务改动方案-草稿.md           账号服务实现方案（第三版）
   ├── 签名参考/                        官方证书参考包（只用于核对指纹）
   ├── 规格/
   │   ├── 00_总览与导航.md … 07_开发拆分建议.md
   │   └── 07-第5节-前端工程约定-草稿.md  已并入 07 第 5 节，留档
   ```
10. **文末新增一节「## 11. 落地规格索引」**（放在「参考来源」之前或之后都可以，建议之前）：

    | 文件 | 内容 | 什么时候看 |
    |---|---|---|
    | [规格/00_总览与导航.md](规格/00_总览与导航.md) | 产品边界、信息架构、页面树、路由表（52 个）、深链、系统分享 | 先看 |
    | [规格/01_布局与组件尺寸.md](规格/01_布局与组件尺寸.md) | 字体、颜色、组件、逐页布局 | 做界面 |
    | [规格/02_交互与动效.md](规格/02_交互与动效.md) | 手势、加载、错误、手机没网与电脑不在线、逐模块交互 | 做交互 |
    | [规格/03_状态机.md](规格/03_状态机.md) | 对话、发送、助理、创作、整理、授权、账号、电脑在线、任务排队等状态机 | 做逻辑 |
    | [规格/04_接口规范.md](规格/04_接口规范.md) | 110 个接口（已存在 63、待新增 47）；第 19 节是账号服务的电脑离线承接 | 做接口 |
    | [规格/05_数据模型与本地存储.md](规格/05_数据模型与本地存储.md) | 数据模型、本地数据库、缓存与离线、语音、偏好、推送兜底 | 做数据层 |
    | [规格/06_验收清单.md](规格/06_验收清单.md) | 481 条验收用例 | 验收 |
    | [规格/07_开发拆分建议.md](规格/07_开发拆分建议.md) | 53 个工作包、里程碑、前端工程约定（第 5 节）、已裁定事项、SR 审查包 | 分派 |
    | [账号服务改动方案-草稿.md](账号服务改动方案-草稿.md) | B 机账号服务的实现方案：推送、连接器、中转、任务排队 | 做账号服务 |
    | [产品审阅-2026-12-02.md](产品审阅-2026-12-02.md) | 本轮规格审阅 | 了解为什么这样改 |
    | [REVISION_BRIEF_2026-12-02.md](REVISION_BRIEF_2026-12-02.md) | 本轮规格修订指令 | 核对修订 |

    表下写：「设计令牌唯一来源：`规范/设计令牌.json`。规格与设计稿不一致时，以规格为准（01 第 9.1 节列出有意差异）。前端工程约定的开发草稿已并入 07 第 5 节。」

---
## 10. 完成检查清单

每个文件改完后，在交付说明里逐项打勾；全部完成后再整体检查一遍。

### 10.1 每个文件

- [ ] 04：第 1.1–1.15 条全部完成；第 2.1 节 63／47，第 2.2 节 110 行；第 19 节 19.1–19.7 齐全；#1–#94 没有改号。
- [ ] 05：第 2.1–2.9 条全部完成；`queue_tasks` 表；语音改为内置 Whisper；推送兜底 11.3、11.4。
- [ ] 07：章节顺序 0–12；开发草稿并入第 5 节并按第 3.7 节修改；原后端第 5 节移到第 10 节（内容不删），07:614 改为「第 4、10 节」；FE-21／22／23、BE-10、CL-07／08、SR-01–04 都是 7 个字段；第 6 节 15 项都是「已裁定」；BE-06 改为「做技能管理（FE-21）」；第 12 节收尾说明。
- [ ] 03：401 行文字和 04 第 1.4 节一致；电脑不在线时消息不排队；第 20.1 节电脑在线状态；第 23 节任务排队状态机；验证码流程。
- [ ] 02：4.5 大文本三条；7.6 电脑不在线；10.13 排队；10.21 验证码流程；10.22 排队任务页。
- [ ] 01：错字两处（01:1395 项目管家→项目助理；01:1487 作品→创作）；01:1690、01:2167、01:2179 三处承诺改写；01:2261 GitHub 登录段；宋体子集；新页 7.54–7.57。
- [ ] 00：00:127「七」→「六」并补三个新入口；B6；路由 52；思考控制「已存在」；删除两条邮件链接深链；加 `flux://connector-link`、`flux://queue/{taskId}`。
- [ ] 06：19 条改写；新增 26 条；总数 481；0.2 加没有 GMS 的手机，0.3 加可关机的测试电脑。
- [ ] README：第 190 行、第 183 行标题、第 189 行语音改写；第 11 节「落地规格索引」。

### 10.2 跨文件一致（全部改完后在 `规格/` 和 README 上运行）

- [ ] 计数：`rg -n "456|455 条|94 条|94（|55 个|39 个|48 个路由|47 个工作包|14 组|103 个|54 个"` 只剩「修订前」的说明；接口 110（63／47）、字段扩展 13 组、路由 52、用例 481、工作包 53 在 00、04、06、07、README 中一致。
- [ ] 用例数：`rg -c '^- \[ \] \*\*AC-[A-Z0-9]+-[0-9]{3}\*\*' 规格/06_验收清单.md` 等于 481；07 第 9 节分配表合计 481。
- [ ] 错字：00:127「六」；07 第 0.1 节与 07:769 先改 455（再按新增写 481）；04:1342 为 `claude_account.py:20-60`；01:1395「项目助理」；01:1487「创作」。
- [ ] 第 0.9 节表中每一条过时引用都已替换。
- [ ] 承诺：`rg -n "闭环|不要求电脑|无需桌面|不以桌面|电脑关机也|云端完成|常驻创作库"` 没有「电脑关机也能完成需要模型的任务」之类的说法。
- [ ] 账号服务：`rg -n "不改账号|不改 B 机|只出 OpenAPI|不写实现"` 没有残留；新接口路径都在 `/api/app/*`；#10 是 `POST /api/auth/password`，#11 是 `POST /api/auth/logout/token`。
- [ ] 邮件链接：`rg -n "assetlinks|App Links|邮件链接|reset/validate|app/reset|app/verify"` 只剩「不做」的说明。
- [ ] 签名：`rg -n "ec560d8d7ae3"` 在 07 和 06 里都是完整指纹；全部规格里没有任何口令（`rg -in "password\s*=|storePassword|keyPassword|口令[：:]"` 无命中）。
- [ ] 令牌路径：`rg -n "设计令牌"` 都是 `规范/设计令牌.json`。
- [ ] 思考档位：00、03、04、05、06 都用 `none`／`low`／`medium`／`high` 和中文标签；没有「参考仓库没有思考参数」。
- [ ] DSH：没有「写死隐藏 DSH」的说法。
- [ ] 技能管理：00、01、02、04、07 都有 FE-21 和 `me/skills*`。
- [ ] #70／#71：04 第 17 节有 `/automations`、`/file-library`、`/agent-capabilities`、`/desktop/*`，并说明自动化不是提醒。
- [ ] 语音：没有「不打包语音模型」「下载系统模型」的说法；06 AC-PERF-040 是 APK ≤ 150 MB。
- [ ] 没有用 git；没有改 `/workspace/flux-spec-ref`、`/workspace/flux`；开发草稿文件和账号服务方案文件没有被修改或删除。

### 10.3 范围外，交付时提给产品

- `交互与状态说明.md` 第十一节「手机闭环验收路径」（第 220 行）等处可能也有「电脑关机也能完成」的说法，不在本次 00–07 和 README 的修订范围内，请产品决定是否一起改。
- 账号服务方案 6.3 的连接器回调方式要按审阅 C9 改（第 0.8 节 H9）。
- Firebase 项目与 FCM 凭据：待用户确认。

---

## 附录 Z：@产品 2026-12-02 01:50 前追加的定稿（优先级高于前文，冲突时以本节为准）

Z1. 规格 03 中 MCP 连接器的 PATCH **不要求**幂等标识（Idempotency-Key），只用 `expected_version`，版本冲突返回 409。与 04 §13.4 保持一致；04、06 相关描述同步。

Z2. 排队方案定稿：
- 04 §14.1 新增通知类型 `queue_done`、`queue_failed`、`queue_expired`。电脑在线时直接完成的任务**不推送**。
- 保留期：排队任务记录 7 天，通知 30 天。
- 可入队任务类型（仅此五类）：`organize`、`extract`、`create_doc`、`create_page`、`create_design`。普通对话、助理消息不入队（电脑不在线时显示「电脑不在线」并保留草稿）。此条取代前文「决定 E 与 P5 冲突」的处理：以这五类为准。
- 网页提取在手机本地按规则完成，不入队。
- 上传限额：单个文件 50 MB，每人 24 小时 200 MB，全站 1 GB。
- 领取：任一台「接受排队」的电脑都能领任务；手机也可以指定某一台电脑。
- 03（排队状态机）、04（#95–#110 中的队列接口与枚举）、05（`queue_tasks` 表字段与保留期清理）、06（新增/改写验收项）、07（相关 BE/CL/FE 包）、01/02（排队页文案与指定电脑入口）都按此同步。

Z3. @产品 01:51 裁定：
- 连接器 OAuth：按 C9。App 不接触 code，授权回调由浏览器直接打到账号服务，App 只查询授权结果（#84）。不要写 App 调 `POST …/oauth/callback`。
- 推送：FCM 开通前不启用推送，App 用定时查询代替：前台每 60 秒一次，后台每 15 分钟一次（WorkManager）。Firebase/FCM 凭据待定，规格里标「待接入」。
- `/workspace/flux-app-redesign/交互与状态说明.md` 第十一节「手机闭环验收路径」（约第 220 行）一起改成新口径：不需要模型的功能（导入、预览和轻量编辑、提醒、通知）离线可用；需要模型的五类任务入队，显示「电脑不在线，开机后自动处理」，电脑上线后处理并通知，可查看状态、可取消；账号服务不调模型。所有文件口径一致。

Z4. @产品 2026-12-02 上午追加（与 REVISION_BRIEF 一起改；额度恢复后再做）：
- 04 §14.1 新增 `queue_done`、`queue_failed`、`queue_expired` 三种通知（与 Z2 一致），route 白名单按 flux-cloud#6 的文档补齐。
- CL-01 的契约文档（flux-cloud#2）列出了 14 处和 04 第 3 节不一致的地方。已经上线的接口以线上实现为准，请改规格；新增的接口保持规格不变。
