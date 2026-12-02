# Gemini 订阅（PR-S1）

> 状态：实现完成，等待 **安全审查 + 缺陷审查 + 正式验收** 三方明确「通过」后才允许合并 / 发版。
> 本 PR 不部署生产、不改官方应用版本号、不提交账号云仓库。

## 1. 官方路径与查阅日期

查阅日期：**2026-11-30**。

| 用途 | 官方文档 |
| --- | --- |
| 个人 API Key | https://aistudio.google.com/apikey |
| Gemini API Key 说明 | https://ai.google.dev/gemini-api/docs/api-key |
| 企业 Web 应用 OAuth（授权码 + PKCE） | https://developers.google.com/identity/protocols/oauth2/web-server |
| Vertex AI 鉴权 | https://cloud.google.com/vertex-ai/docs/authentication |
| Antigravity 安装 / Gemini Enterprise 说明 | https://antigravity.google/docs/install/ |
| Antigravity FAQ（个人订阅不允许第三方应用） | https://antigravity.google/docs/faq/ |
| Antigravity Additional Terms §6 | https://antigravity.google/terms/ |

结论（产品硬边界）：

- **个人路径不是 OAuth。** 个人 Google AI Free / Pro / Ultra 与 Antigravity 订阅不允许
  第三方应用包装登录（违反 Antigravity Additional Terms §6 与官方 FAQ），可能导致账号被封。
  Flux **不实现** `oauth-personal`，不反向工程 / 复用 Antigravity / `agy` 的 client_id、
  redirect URI 或 token 端点，也不把本机 `agy` 的个人令牌搬进后端或云端。
  个人用户走 **Google AI Studio API Key → Flux 密钥库**，这是谷歌给第三方工具的官方用法。
- **企业路径是标准 OAuth。** Google Cloud 用户登录，仅用于 Gemini Code Assist /
  Vertex AI / Gemini Enterprise；不申请 Gmail / 日历 / 云盘等 Workspace 范围
  （那是 PR-C1 的连接器范围）。
- 失败或未完成的登录绝不标成「已连接」；官方额度拉取不可用时绝不显示「已用尽」。

## 2. 最终回调 URL

```
https://flux.qiuli55.top/mobile/api/v1/gemini/oauth/callback
```

- 浏览器访问的是带 `/mobile` 的公网地址；nginx 会剥掉 `/mobile` 前缀。
- flux-server 实际路由：`/api/v1/gemini/oauth/callback`。
- Google Cloud 控制台登记的回调必须与 `FLUX_GEMINI_OAUTH_REDIRECT_URI` 完全一致。
- 回调返回中文结果页（成功 / 取消 / 失败），授权完成后原端轮询自动刷新为已连接；
  不要求用户手工复制授权码作为主路径。
- 该 GET 回调**豁免** `/api/v1` 的 REST 令牌鉴权（Google 回跳不会带 Flux 令牌），
  安全性由一次性 `state` + PKCE verifier 保证；其余 `/gemini` 端点仍需鉴权。
- **桌面**的本机 flux-server 与 A 机是两个进程，`state` / PKCE 只留在发起
  `start_login()` 的本机内存。桌面内置浏览器在导航到上面的公网回调 URL 时会先截获
  `code` + `state`（或 `error`），取消公网跳转，再 `POST /api/v1/gemini/oauth/callback`
  回本机完成换票——不要以为桌面走 A 机 GET 就能完成登录（A 机没有这份 state，只会
  返回「授权状态已失效」）。

## 3. 企业 Google Cloud OAuth 客户端最小凭据清单

在 Google Cloud Console 准备：

1. **OAuth 客户端类型**：Web application。
2. **Authorized redirect URI**：上面的最终回调 URL。
3. **OAuth 同意屏幕**：外部 / 内部按组织要求；应用名只用官方连接所需的名称，
   不把第三方商标当 Flux 品牌宣传。
4. **启用 API**：`aiplatform.googleapis.com`（Vertex AI）；Gemini Enterprise 按官方开通流程。
5. **范围**（`FLUX_GEMINI_OAUTH_SCOPES`，默认值）：
   - `openid`
   - `email`
   - `profile`
   - `https://www.googleapis.com/auth/cloud-platform`
   - **不要** 加 `gmail` / `calendar` / `drive` / `chat` / `meet` / `tasks`（代码里也会过滤）。
6. **建议的 Cloud 项目**：单独建一个 Flux 企业连接项目，开启结算与 Vertex AI；
   OAuth 成功后用户还要在订阅页填写 **project_id** 与 **location**
   （`global` / `us-central1` 等），否则状态是 `needs_project`，不会假装可跑任务。
7. **刷新令牌**：授权参数固定 `access_type=offline`、`prompt=consent`，以便拿到 refresh_token。

隔离要求（硬性）：

- 不得与 B 机账号云登录 OAuth（`FLUX_CLOUD_GITHUB_*`）共用客户端；
- 不得与 A 机「连接 GitHub」仓库 OAuth（`FLUX_GITHUB_*` / `FLUX_GITHUB_CLIENT_*`，PR-G1）共用；
- 不得与 PR-C1 的 Google Workspace MCP（Gmail/Calendar/Drive）客户端共用。

Flux 使用的新环境变量（与现有变量完全不同）：

```
FLUX_GEMINI_OAUTH_CLIENT_ID
FLUX_GEMINI_OAUTH_CLIENT_SECRET
FLUX_GEMINI_OAUTH_REDIRECT_URI
FLUX_GEMINI_OAUTH_SCOPES
FLUX_GEMINI_SUBSCRIPTION_HOME
FLUX_GEMINI_DEFAULT_LOCATION
FLUX_GEMINI_CLOUD_SYNC
FLUX_GEMINI_CLOUD_BASE_URL
FLUX_GEMINI_CLOUD_SECRET
```

仓库里不写任何真实 client secret；`.env.example` 只有空占位和注释。

## 4. OAuth 协议与状态机

严格使用 Google 官方 OAuth 2.0 授权码 + PKCE（S256）：

- 授权：`https://accounts.google.com/o/oauth2/v2/auth`
- 换票：`https://oauth2.googleapis.com/token`
- 撤销：`https://oauth2.googleapis.com/revoke`
- 账号展示：`https://www.googleapis.com/oauth2/v3/userinfo`，只取 email / name，
  token 不返回给任何客户端。

状态：

| status | 含义 |
| --- | --- |
| `disconnected` | 未连接（已配置企业客户端） |
| `pending` | 有进行中的登录（`pending_login`） |
| `needs_project` | 企业授权成功，但缺 project_id / location |
| `needs_reauth` | refresh token 失效，需要重新登录 |
| `connected` | 企业授权 + 项目配置齐全，`logged_in=true` |
| `failed` | 最近一次登录失败 |
| `unavailable` | 未配置企业 OAuth 客户端（个人 API Key 路径仍可用） |

`logged_in` 只在 `connected` 时为 true；API Key 不算 `logged_in`（那是密钥库）。

API（`/api/v1`）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/gemini` | 状态、邮箱 / 项目、个人路径、额度说明、`has_api_key` |
| POST | `/gemini/login` | 仅启动企业 Google Cloud OAuth，返回 `authorize_url` + `login_id` |
| GET | `/gemini/login/{login_id}` | 轮询 `pending` / `success` / `failed` |
| GET | `/gemini/oauth/callback` | 浏览器 HTTPS 回调，返回中文 HTML |
| POST | `/gemini/oauth/callback` | 客户端回传 code + state（双通道） |
| POST | `/gemini/project` | 保存 project_id + location |
| POST | `/gemini/logout` | 撤销 token、删除本机 + 账号云托管凭据 |

响应与日志永远不出现 access / refresh / id token 或 client_secret。

## 5. 个人路径：API Key + 密钥库

- 密钥库新增供应商 `gemini`（`PROVIDER_GEMINI`），默认 Base URL 为官方
  `https://generativelanguage.googleapis.com/v1beta`。
- 支持的 runtime：至少 `opencode`（使用 `@ai-sdk/google` 原生协议）；
  `dsh` / `codex` / `claude-code` 的协议约束不放宽。
- 三端密钥库都增加「Gemini（Google AI Studio）」选项：
  - Android `V2KeyVault.kt`
  - Web `KeyVaultPanel.tsx`
  - 桌面 `SettingsViewModel.ProviderOptions`
- 订阅页的「保存 API Key」打开现有密钥库，并预选 `gemini` 供应商：
  - Android：`KeyVaultSheet(initialProvider = "gemini")`
  - 桌面：切到设置 → 密钥库 → 新建，并把供应商设为 `gemini`
  - Web：`queueKeyVaultProvider("gemini")` → 设置页密钥库自动打开新增表单

个人路径文案明确：**这是谷歌给第三方工具的官方用法，不是包装个人 Antigravity 登录。**

## 6. 额度：目前不能稳定展示官方配额

结论：**没有**面向第三方的 Antigravity / 消费级 Gemini 配额 API，本 PR 不伪造任何数字。

- `quota.official_quota_wired = false`
- `quota.official_quota_error` 保持 `null`（不代表用尽）
- `quota.local_usage = null`（当前没有 Gemini 本地记账接入）
- `quota.message` 明确写「尚未接入官方额度接口，不展示估算数字，也不把失败当成耗尽」

后续若拿到稳定、可脚本化的官方接口，再按现有 billing 快照模式接入。

## 7. 与 PR #47（`feat/cursor-antigravity-agents`）如何共享

- 本 PR **不叠在 #47 上**，也不修改 `antigravity_account.py`、`browser_cli_account.py`、
  adapters / runtimes 的 #47 改动。
- 提供稳定的 `GET /api/v1/gemini` 状态 API，供 #47 合并后复用：
  - 企业 Gemini 通道读取 `auth_mode=enterprise`、`email`、`project_id`、`location`；
  - 密钥库 `provider=gemini` 的 API Key 可作为个人通道；
  - 用户不需要在「连接器」和「订阅」里各登一次企业账号。
- 个人 `agy` 登录仍只留在用户本机的官方客户端，不进入 Flux 后端 / 云端。

## 8. 账号云托管（供验收后授权部署；本 PR 不部署生产）

设计目标：一端登录全端继承，一端退出全端失效；账号云不可用时本机加密存储仍能工作。
代码位于 `backend/flux/core/gemini_subscription/cloud.py`，默认关闭
（`FLUX_GEMINI_CLOUD_SYNC=false`）。

### 8.1 表结构（B 机账号云）

```sql
CREATE TABLE gemini_subscriptions (
    user_id     VARCHAR(64) PRIMARY KEY,   -- Flux user_id
    payload     TEXT        NOT NULL,      -- base64(SecretBox(json))，服务端不可读明文
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

`payload` 在 Flux 本机用「**独立**的 Gemini 账号云加密密钥 + 本机账号云会话 user_id」
派生的 SecretBox 加密后才上传；账号云数据库只保存密文，不接触 refresh token 明文。
加密密钥**禁止**回落到 `FLUX_CLOUD_SECRET_KEY`（账号云 JWT 的 HS256 签名密钥）。

### 8.2 用户资源路由（不在 `/api/v1` 下）

用户身份由服务端从**已验签的 Bearer JWT** 推导，路径中不携带 user_id，客户端也
**不得**发送 `X-Flux-User` 自报身份：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/connectors/gemini-subscription` | 返回 `{"success":true,"data":{"payload":"..."}}`；无记录返回 404 |
| PUT | `/api/connectors/gemini-subscription` | 请求体 `{"payload":"..."}`，按 JWT 推导的 user_id upsert |
| DELETE | `/api/connectors/gemini-subscription` | 删除当前 JWT 用户的记录；不存在也返回成功 |

鉴权头：

```
Authorization: Bearer <账号云 access token>
```

服务端必须：验签 JWT、校验 `exp` / 签发方、从 `sub`（或账号云用户声明）推导
user_id；**忽略并拒绝** `X-Flux-User`；不得把 JWT 的 HMAC 签名密钥当作信封密钥。

为防重放，建议服务端对 PUT / DELETE 额外校验 `X-Flux-Timestamp`（±5 分钟）与
一次性 nonce；各端客户端的 GET 只读请求也应在会话过期时用 refresh token 续期。

### 8.3 环境变量

flux-server（`FLUX_GEMINI_CLOUD_SYNC=false` 为默认，关闭时完全走本机加密存储）：

```
FLUX_GEMINI_CLOUD_SYNC=true
FLUX_GEMINI_CLOUD_BASE_URL=https://flux.qiuli55.top
FLUX_GEMINI_CLOUD_SECRET=<独立随机密钥，至少 32 字节；不得与 FLUX_CLOUD_SECRET_KEY 相同>
```

- `FLUX_GEMINI_CLOUD_SECRET` 缺失或与 `FLUX_CLOUD_SECRET_KEY` 相同时，同步自动关闭，
  状态的 `cloud_ready=false`、`cloud_error` 给出明确中文原因，且不会上传 / 下载凭据。
- 账号云（B 机）只需要验证 Flux 签发的 Bearer JWT；不需要、也不应接收共享加密密钥。
- 推荐服务端按用户用 KMS 托管信封密钥，或至少让 flux-server 的独立密钥只用于加密
  而不参与 JWT 签名。

同步语义：

- 登录 / 保存项目成功 → 本机落盘后推送云端；
- 状态查询时云端为权威：云端有记录则采用；云端 404 且本机曾同步过 → 清除本机；
- 退出 → 先撤销 Google token（检查 HTTP 状态）→ 删除云端 → 删除本机；
- 撤销或云端删除失败**不假装成功**：撤销失败在响应里提示到 Google 账号权限页手动撤销；
  云端删除失败会持久化「退出墓碑」并向调用方报错，重启后先重试删除，绝不把旧记录
  重新采纳为已登录；
- 云端失败只记 `cloud_error`，保留本机可用状态，不阻塞用户。

**不要** 在 `/workspace/b-account-service` 里 commit；验收通过后再授权部署。

## 9. 存储与安全

- 本机：`~/.flux/gemini-subscription/account.json`（目录 0700，文件 0600），
  可用 `FLUX_GEMINI_SUBSCRIPTION_HOME` 覆盖。
- refresh / access token 用密钥库主密钥 `SecretBox` 信封加密；磁盘上不出现明文。
- OAuth `state` 一次性消费、10 分钟过期；PKCE verifier 只存在服务端内存，
  不落盘、不下发客户端。
- 退出时尽力调用官方 revoke；撤销失败不阻塞本机 / 云端删除。
- 登录失败、用户取消、缺 client、state 失效都有中文原因，`logged_in=false`。

## 10. 触及文件与冲突面

后端：

- 新增 `backend/flux/core/gemini_subscription/{__init__,service,cloud}.py`
- 新增 `backend/flux/api/v1/gemini.py`
- 新增 `backend/tests/test_gemini_subscription.py`
- 增量：`backend/flux/api/v1/__init__.py`、`container.py`、`config.py`、`schemas/api.py`
- 增量：`backend/flux/main.py`（仅把浏览器回调挂到免鉴权面）
- 增量：`backend/flux/core/agent_runtime/model_catalog.py`（新增 gemini 供应商）
- 增量：`backend/flux/core/agent_runtime/runtimes/cli.py`（opencode 的 Gemini npm 适配，1 处）
- 增量：`backend/flux/core/key_vault/probe.py`（Gemini 用官方 ListModels 探测）

移动端：

- 新增 `data/GeminiSubscriptionModels.kt`、`data/GeminiSubscriptionApi.kt`
- 增量：`SubscriptionScreens.kt`、`V2AppViewModel.kt`、`V2Root.kt`、
  `V2KeyVault.kt`、`Models.kt`、`V2SubscriptionLogicTest.kt`

桌面：

- 新增 `Models/SubscriptionModels.cs`、`Services/SubscriptionsApiClient.cs`、
  `ViewModels/SubscriptionsViewModel.cs`、`Views/SubscriptionsView.axaml(.cs)`
- 增量：`MainWindowViewModel.cs`（导航 + 打开浏览器 + 打开密钥库）、
  `BrowserViewModel.cs` / `BrowserView.axaml.cs`（待打开地址）、
  `SettingsViewModel.cs`（供应商列表 +1 项）

Web：

- 新增 `pages/SubscriptionsPage.tsx`、`api/subscriptions.ts`、`api/subscriptions.test.ts`、
  `app/keyVaultIntent.ts`
- 增量：`router.ts`、`shell/nav.ts`、`shell/Shell.tsx`、`app/commands.tsx`、
  `pages/SettingsPage.tsx`、`components/KeyVaultPanel.tsx`、`api/types.ts`

其它：`docs/openapi.json`（重新导出）、`.env.example`、本文件。

高冲突面提醒：

- `config.py` / `container.py` / `api/v1/__init__.py` / `model_catalog.py` 只做末尾或单点增量，
  未重排无关代码；与 #46–#48 合并时冲突应只落在新增行附近。
- 未修改 #47 的 `antigravity_account.py`、`browser_cli_account.py`、adapters / runtimes。
- 未修改桌面 `SoloViewModel.cs`、`FluxApiClient.cs`、`SkillsView.axaml`、`PlatformModels.cs`。
  `SettingsViewModel.cs` 仅供应商数组加 `"gemini"` 一项（产品要求桌面密钥库出现该选项）。

## 11. 测试与验证记录

环境：Python venv `/workspace/flux-github-unified-oauth/.venv`；Node 24 + 复用同仓库
`node_modules` 做类型检查与 vitest；Android JDK 21 / SDK 路径见本机记录；本机无 `dotnet`。

| 检查 | 结果 |
| --- | --- |
| `cd backend && python -m ruff check` | 通过（All checks passed） |
| `pytest tests/test_gemini_subscription.py tests/test_keys_api.py tests/test_key_vault_runtime.py` | 31 passed |
| `python scripts/export_openapi.py` | 已写入 `docs/openapi.json`（189 条路径） |
| `cd apps/web-dashboard && npx tsc -b` | 通过 |
| `npx vitest run` | 10 个文件 / 95 个用例通过 |
| Android `:app:testDebugUnitTest --tests V2SubscriptionLogicTest` | BUILD SUCCESSFUL |
| 桌面 Avalonia 编译 | 本机无 `dotnet`，未运行；改动已按现有 MVVM / ViewLocator 约定新增 |

新增后端用例覆盖：

1. 未配置 client 时启动登录失败且 `logged_in=false`；
2. 回调成功 → `needs_project`，填项目后 `connected`，响应无 token；
3. 错误 code / 错误 state / 缺 code 不标已连接，中文原因；
4. logout 后本机与后续状态均未连接；
5. 个人路径是 API Key，启动企业 OAuth 不会把 Antigravity 标成已连接；
6. 无官方额度接口时 `official_quota_wired=false`，不出现编造数字；
7. 密钥库接受 `gemini` 供应商，状态只回布尔 `has_api_key`；
8. Gemini 密钥探测走官方 ListModels，不去请求不存在的 chat 端点。

## 12. 发布门槛

合并 / 发版必须同时满足：

- 安全审查明确「通过」（凭据隔离、无 token 泄露、OAuth state/PKCE、账号云 HMAC）；
- 缺陷审查明确「通过」（状态机、失败路径、三端 UI 不误标已连接）；
- 正式验收明确「通过」（个人 API Key 路径 + 企业 OAuth 端到端 + 退出全端失效）。

在此之前：不合并、不发版、不部署生产、不修改官方应用版本号。
