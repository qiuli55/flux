# Android 账号云配套改动结果

分支：`feat/android-account-security`（worktree `/workspace/flux-account-security`，基于 `origin/main` / f91e066）
版本：保持 `versionName 0.9.19`、`versionCode 1004` 不变；未改签名配置、未运行发布脚本、未打正式签名包。

## 一、界面与交互

### 1. V2 登录页（生产入口）

`apps/mobile-controller/.../ui/v2/V2AuthScreens.kt` 的 `V2LoginScreen`：

- 启动时由 `LoginViewModel` 探测 `GET /api/auth/mail-status`；网络失败按 `enabled=false` 处理。
- 探测完成后，在「使用 GitHub 登录」下方、与「手动连接服务器」同级展示文本入口：
  - 始终展示「注册」；
  - `mail-status.enabled=true` 时额外展示「忘记密码」；
  - 发信不可用时隐藏「忘记密码」，注册走无验证码模式。
- 注册面板（底部 Sheet）：
  - 字段：邮箱、用户名、密码；发信可用时增加验证码与「发送验证码」。
  - 发送验证码 60 秒本地冷却倒计时，调用 `POST /api/auth/register/send-code`。
  - 发信可用时必须填写验证码；不可用时调用 `POST /api/auth/register/token` 且不带 `code`。
  - 密码前端预检：至少 8 位、同时含字母和数字、不能等于邮箱 / 邮箱 @ 前本地部分 / 用户名（忽略大小写）；最终以服务端校验为准。
  - 注册成功直接落会话（`FluxEnv.settings.saveAccount`）并调用 `onSignedIn` 进入 App。
  - 发信关闭时若接口拒绝，展示服务端中文并附加“当前邮件服务未开启”的提示。
- 忘记密码面板（底部 Sheet）：
  - 邮箱 → 发送验证码（60 秒冷却，`POST /api/auth/password/forgot`）→ 验证码 + 新密码 → `POST /api/auth/password/reset`。
  - 成功后关闭面板、回到登录页，提示「密码已重置，请使用新密码登录」；不自动登录、不写会话。
  - 文案中性，不枚举账号是否存在。
- 登录 / GitHub OAuth / 手动连接行为保持不变；未改主题、未改底栏。
- 旧的 `ui/auth/LoginScreen.kt` 未改（已不是生产入口），因此旧页面暂未加注册/忘记密码入口。

### 2. 「我的」账号与安全

`V2Profile.kt` / `V2Root.kt` / `V2AppViewModel.kt`：

- 账号卡点击和新增的「账号与安全」行都走同一个 `onOpenAccountSecurity` 回调，不再误链「通知与偏好」。
- 「通知与偏好」行保持原 `onOpenSettings` 行为。
- 未登录账号云（如手动连接）时点击账号卡或「账号与安全」，Toast 提示需要先登录 Flux 账号，不会打开必然失败的账号页。
- 已登录时：
  - access 即将过期先用 `CloudApi.refresh` 续期，合并已有 `deviceId/deviceName` 后写回 `saveAccount`，并同步中转令牌；
  - 调 `POST /api/auth/web-session`（`Authorization: Bearer <access_token>`）；
  - 用返回的 `url` 走既有 `openInternalBrowser` / `V2Route.Browser(url, origin=Profile)` 在内置浏览器打开；
  - 失败 Toast 中文错误，不打开裸 `/account`。
- `PROFILE_SETTINGS_TITLES` 增加「账号与安全」；`V2BrowserEntryTest` 与新 Profile 测试同步更新构造参数。

### 3. API 客户端

`data/Account.kt`：

- 新增 `CloudAuthApi` 接口（便于 JVM 注入假实现），`CloudApi` 实现它；生产仍只用 `CloudApi`。
- 新增接口方法与模型：
  - `GET /api/auth/mail-status` → `MailStatus`
  - `POST /api/auth/register/send-code`
  - `POST /api/auth/register/token`（无验证码时不发 `code` 字段）
  - `POST /api/auth/password/forgot`
  - `POST /api/auth/password/reset`
  - `POST /api/auth/web-session` → `WebSessionResponse`（`url` / `expires_in`）
- 错误解析改为复用 `parseApiError`：兼容 `{"detail":"中文"}`、`{"detail":[{"msg":"中文",...}]}`、`{"message":"中文"}`；不再只在 `Map<String,String>` 上取 `detail` 导致数组文案丢失。新增 `parseCloudError` 封装并有单测。
- 登录 / 换取 / 续期（refresh token 写回逻辑）未改变。

## 二、测试

在 worktree 中执行：

```bash
cd /workspace/flux-account-security/apps/mobile-controller
JAVA_HOME=/home/box/opt/jdk-21.0.13+9 \
ANDROID_HOME=/home/box/Android/Sdk \
ANDROID_SDK_ROOT=/home/box/Android/Sdk \
./gradlew :app:testDebugUnitTest \
  --tests 'top.qiuli55.flux.mobile.ui.v2.*' \
  --tests 'top.qiuli55.flux.mobile.ui.auth.*' \
  --tests 'top.qiuli55.flux.mobile.data.*'
```

结果：`BUILD SUCCESSFUL`。

随后执行全量：

```bash
JAVA_HOME=/home/box/opt/jdk-21.0.13+9 \
ANDROID_HOME=/home/box/Android/Sdk \
ANDROID_SDK_ROOT=/home/box/Android/Sdk \
./gradlew :app:testDebugUnitTest
```

结果：`BUILD SUCCESSFUL`，共 333 个测试，0 failures / 0 errors。

新增/更新的测试：

- `ui/auth/LoginAccessViewModelTest.kt`（JVM / Robolectric）：
  - 发信关闭时注册不带验证码，成功写会话并回调登录；
  - 发信开启时缺验证码会拦截；
  - 发送验证码进入 60 秒冷却；
  - 重置密码不写会话、回到登录页并给出提示；
  - 密码规则与邮箱格式纯函数。
- `ui/v2/V2LoginAccessTest.kt`（Robolectric Compose）：
  - 发信开启时能看到「注册」「忘记密码」；
  - 发信关闭时看不到「忘记密码」，仍能看到「注册」；
  - 点「注册」能打开注册面板。
- `ui/v2/V2ProfileAccountSecurityTest.kt`（Robolectric Compose）：
  - 「账号与安全」可见；
  - 点账号卡 / 点「账号与安全」都走账号安全回调，不走设置；
  - 「通知与偏好」仍走设置回调。
- `data/CloudApiErrorTest.kt`：字符串 detail、数组 detail、409 冲突文案、message 字段、空响应兜底。
- 同步更新 `V2BrowserEntryTest`、`V2ConnectorLogicTest`。

**未做真机测试**：未在真机/模拟器上登录、注册、发送验证码、重置密码或打开账号云网页；上述结论仅来自 JVM / Robolectric 单元测试与编译。

## 三、三个客户端现状

- **Web / 桌面端（desktop-avalonia / web-dashboard）**：未改，继续走账号云 `/login` 网页登录。
- **Android**：
  - V2 登录页新增邮箱注册与忘记密码（受 `mail-status` 控制）；
  - 「我的」新增「账号与安全」，通过 `web-session` 带着登录态在内置浏览器打开账号云账号页；
  - CloudApi 错误文案解析覆盖 FastAPI 字符串/数组 detail。

## 四、未做项与原因

- 未做邮箱验证码登录、2FA / 通行密钥、营销增长、完整原生账号后台（改邮箱 / 导出 / 注销仍以账号云网页为主）。
- 未为 Web / 桌面端新增原生登录页。
- 旧 `ui/auth/LoginScreen.kt` 未同步注册/忘记密码入口：它已不是生产入口，避免把非生产页面也纳入本次改动范围。
- 未升版本、未改正式签名、未 push、未创建 PR、未 merge。
