你在 /workspace/flux-account-security 为官方 Android 客户端实现「账号云配套」改动。这是 qiuli55/flux 的独立 worktree，分支 feat/android-account-security，从 origin/main（0.9.19 / versionCode 1004，提交 f91e066）拉出。

硬性约束：
- 只改这个 worktree 里的文件。可以 git commit，但不要 push，不要 gh pr create，不要 merge 到 main。
- 不要升版本：必须保持 versionName 0.9.19、versionCode 1004。不要改正式签名配置，不要运行 deploy/release-mobile.sh，不要打正式签名包。
- 业务代码用当前仓库既有 Kotlin / Compose 风格，用户可见文案一律简体中文。
- 不要改底栏，不要改整体黑白主题。
- 不要做：邮箱验证码登录、2FA/通行密钥、营销增长、完整账号管理原生后台（改邮箱/导出/注销以打开账号云网页为主）。
- 官方 Web / 桌面端继续走账号云 /login，不要为它们再做一套原生页，也不要改 desktop-avalonia / web-dashboard 的登录实现，除非为了确认而只读。
- 提交信息用简体中文或中英混合，说明范围；可在正文注明 Co-authored-by: Claude Code <noreply@anthropic.com>。
- 完成后把摘要写入 /workspace/flux-account-security-notes/android-result.md（不要写密钥或真实邮箱）。

生产入口是 MainActivity → FluxV2Root → V2LoginScreen（apps/mobile-controller/.../ui/v2/V2AuthScreens.kt）与「我的」V2ProfileScreen。旧的 ui/auth/LoginScreen.kt 经 AppNav 已不是生产入口；登录逻辑请放在共用的 LoginViewModel / CloudApi，V2 登录页必须改到位。旧 LoginScreen 若能低成本同步加上「注册/忘记密码」入口更好，但不是必须。

## 账号云接口（已约定，不要自己另做一套验证码）

Base URL 沿用 AccountSession.DEFAULT_CLOUD_URL / session.cloudUrl（https://flux.qiuli55.top）。

已有：
- GET /api/auth/mail-status → {"enabled": bool}
- POST /api/auth/register/send-code  body {"email"}
- POST /api/auth/register/token  body {"email","username","password","code"} → 与 /login/token 相同的 TokenOut（access_token / refresh_token / expires_in / user）
- POST /api/auth/password/forgot  body {"email"}
- POST /api/auth/password/reset  body {"email","code","new_password"}
- POST /api/auth/login/token、POST /api/auth/exchange、POST /api/auth/token（refresh，必须继续把新 refresh_token 写回会话）
- POST /api/auth/web-session（需登录，Authorization: Bearer <access_token>）→ {"url":"https://.../api/auth/web-session/enter?code=...","expires_in":秒}

错误体可能是 FastAPI 的 {"detail": "中文"} 或 {"detail":[{"msg":"中文",...}]} 或 {"message":"..."}。CloudApi 必须把服务端中文文案展示给用户（409 统一冲突文案、验证码无效、密码规则等）。改进现有 detail 解析，不要只在 Map<String,String> 上解码导致数组 detail 丢失。

## 一、登录页：邮箱注册和忘记密码

在 V2LoginScreen 上做，风格与现有黑白登录页一致（V2LoginField / PrimaryButton / GhostButton / Label），不要换主题、不要改底栏。

- 启动时探测 GET /api/auth/mail-status。网络失败当作 enabled=false（宁可少露出会失败的主路径）。
- 发信可用（enabled=true）时：展示「注册」和「忘记密码」入口（文本按钮即可，与「手动连接服务器」同一量级，不要压过「登录」和「使用 GitHub 登录」）。
- 发信不可用：
  - 不要露出「忘记密码」主路径。
  - 注册：账号云在 mail 关闭时仍允许无验证码注册。可以提供「注册」：邮箱、用户名、密码，不显示发码，调用 register/token 且不带 code（或 code=null）。若接口拒绝，展示服务端中文并说明暂时可能需要发信。
- GitHub 登录与手动连接保留，行为不变。

注册（mail 开启）：
- 字段：邮箱、用户名、密码、「发送验证码」、验证码，然后提交。
- 发信可用时必须带有效验证码。
- 发送验证码按钮 60 秒冷却（本地倒计时）。调用 /api/auth/register/send-code。
- 文案保持中性，不暴露邮箱是否已注册；冲突展示服务端统一 409 文案。
- 密码规则与现网一致（可先做前端提示，但仍以服务端为准）：至少 8 位，同时含字母和数字，不能和邮箱、邮箱 @ 前本地部分或用户名相同（忽略大小写）。
- 注册成功后必须直接登录：用 /api/auth/register/token，成功后与 login() 一样 FluxEnv.settings.saveAccount(session) 并 onSignedIn(session)。

忘记密码：
- 填邮箱 → 发送验证码（60 秒冷却，/password/forgot）→ 填验证码和新密码（同样的新密码规则）→ /password/reset。
- 成功后回到登录页，提示「密码已重置，请使用新密码登录」（或服务端 message），不要自动登录，不要写会话。
- 对外文案保持中性，不枚举账号是否存在。forgot 接口本来就返回中性 200。

错误提示展示服务端中文文案。busy 时防止重复提交。

建议：用 sheet / 子状态扩展 LoginUiState，避免把 V2LoginScreen 堆成难维护的长文件；可参考 ManualConnectSheet 的交互。

## 二、「我的」增加「账号与安全」，不要误链到「通知与偏好」

现状：V2ProfileScreen 里 AccountCard 的 onClick = onOpenSettings，会打开「通知与偏好」。这必须改掉。

要求：
- 在账号卡（点击账号卡）和/或旁边增加「账号与安全」入口。推荐：账号卡点击 + 紧挨账号卡的一行「账号与安全」，两处都走同一回调。
- 「通知与偏好」那一行继续走 onOpenSettings，不要删。
- 不要改底栏。

登录态（存在 Flux 账号云 AccountSession，有 access/refresh）下打开账号云账号页：
1. 如 access 即将过期，先按现有逻辑 CloudApi.refresh，并把新的 refresh_token / access_token 写回 FluxEnv.settings.saveAccount（与 AppNav / DeviceListViewModel 一样合并已有 deviceId 等字段，不要把设备信息冲掉）。
2. POST /api/auth/web-session，带 Authorization: Bearer <access_token>。
3. 用返回的 url，调用已有 openInternalBrowser / V2Route.Browser(url, origin=Profile) 在内置浏览器打开。站点策略已持久化 cookie，并允许 https。不要改成系统外部浏览器（除非内置浏览器完全打不开该 https URL）。
4. 失败时 Toast 或页面提示中文错误，不要假装已经打开；也不要打开一个会落到未登录 /login 的裸 /account（那就没带上登录态）。

未登录账号云（例如仅「手动连接」）：不要把用户带到一个必然失败的账号页。隐藏「账号与安全」或点击后说明需要先登录 Flux 账号。账号卡在未登录时也不要再跳「通知与偏好」。

在 V2Root 里接线：给 V2ProfileScreen 增加 onOpenAccountSecurity（或等价）回调。更新所有构造点，包括测试 V2BrowserEntryTest。

PROFILE_SETTINGS_TITLES：若新增了可见行「账号与安全」，把它加进去；不要把「通知与偏好」去掉。V2ConnectorLogicTest 若断言标题列表，一起更新。

## 三、测试

补 JVM/Robolectric 测试（不要加必须的新依赖；若要用 MockWebServer，需确认已能通过现有依赖获得，否则把 HTTP 解析/密码规则做成可单测的纯函数）。

至少包括：
- 登录页：mail enabled 时能看到「注册」「忘记密码」；mail disabled 时看不到「忘记密码」主路径。
- 注册成功路径会调用 register/token 并写出会话（可用假 CloudApi 或把 API 做成可注入；若改 LoginViewModel 构造，保持 V2 里 viewModel() 默认仍能用）。
- 重置成功不写会话，只回到登录提示。
- 「我的」：能看到「账号与安全」；点击账号卡或该入口走账号与安全回调，而不是 onOpenSettings；「通知与偏好」仍走 onOpenSettings。更新 V2BrowserEntryTest，使其在新的构造参数下仍通过。
- CloudApi / 错误解析：能取出 detail 为字符串或数组时的中文消息。
- 密码规则纯函数（若提取了）：弱密码、与邮箱/用户名相同会被拒，password123 这类可通过本地预检。

在 worktree 里跑相关单元测试，例如：

```bash
cd /workspace/flux-account-security/apps/mobile-controller
./gradlew :app:testDebugUnitTest --tests 'top.qiuli55.flux.mobile.ui.v2.*' --tests 'top.qiuli55.flux.mobile.ui.auth.*' --tests 'top.qiuli55.flux.mobile.data.*' 
```

如果全量 debug unit test 也能跑且时间可接受，优先跑与本次相关的测试并尽量确保没有破坏已有 V2 测试（尤其 V2BrowserEntryTest、V2ConnectorLogicTest）。

不要跑需要真机/模拟器的 instrumented 测试。不要在结果里假装做过真机注册/重置。在 android-result.md 写清：跑了哪些单元测试、没做真机登录/注册/重置。

## 提交

改动完成后，在本 worktree 提交一次（或逻辑清晰的两三次）。不要 push。工作区应只含这次相关改动。结果文件不要放进 git 仓库内（写到 /workspace/flux-account-security-notes/android-result.md）。

android-result.md 包括：改了哪些界面和 API 客户端、测试命令与结果、三个客户端现状（Web/桌面未改、仍走账号云网页；Android 新增了什么）、未做项与原因、明确写「未做真机测试」。
