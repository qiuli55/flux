# 07 第 5 节 前端工程约定（FE-00 第一份交付物 · 草稿）

> 状态：**草稿，待 @产品 确认**。确认前只按本节搭骨架，不大面积写业务代码。
> 适用范围：Flux Android App 重做（`apps/mobile-controller`），FE-00 到 FE-20、QA-01/QA-04、后续FE-21与 M3 审批包。
> 基线：`qiuli55/flux` main `fae0571`（#70、#71 已合入）。规格：`/workspace/flux-app-redesign/规格/00–07`；裁定：`产品审阅-2026-12-02.md` 与 2026-12-02 产品追加裁定。三者冲突时：**追加裁定 > 审阅报告 > 本节 > 00–07**。
> 本节补的是 07 中被引用、但缺失的第 5 节（07:57 引 5.3，07:236 引第 5 节，07:242 引 5.1，07:328 引 5.2）。编号沿用：5.1 模块结构、5.2 跨包接口、5.3 归属与改动规则；另增 5.4–5.10。

---

## 5.0 已定裁定在工程上的落点（速查）

| 裁定 | 工程落点（本节小节） |
|---|---|
| 只做 1 对 1，不暴露群聊，不调 `/api/v1/groups` | 不建任何 group DTO/路由/仓库；扫描规则 BAN-GROUP（5.9） |
| 界面简体中文；底部导航「对话 / 创作 / 我的」；用户可见词用「创作」 | 只有 `values/`（zh-CN）字符串；Tab 常量归 `:core:navigation`；用词扫描（5.8、5.9） |
| 视觉方向「纸间」，深浅两套，令牌以 `规范/设计令牌.json` 为准 | `:core:designsystem` 唯一拥有令牌；JSON → 代码生成 + 等值测试（5.6） |
| 本地库 SQLCipher | `:core:database`，一个账号一个加密库（5.5.3） |
| 推送：FCM + 本地提醒 + 定期拉未读兜底 | `:core:push`（5.1、5.7） |
| 不声明位置权限 | 合并后 Manifest 检查（5.7、5.9） |
| Whisper 模型打进安装包，首次使用不下载、不上传音频 | `:feature:voice` 携带模型与 whisper.cpp（5.1、5.7） |
| release 只用官方签名；找不到 keystore 构建失败，不回落 debug | 约定插件 `flux.android.application`（5.7） |
| 只有「发送消息」在续期后带幂等键重发一次 | `:core:network` 的 `ReplayPolicy`（5.2.3） |
| 手机审批首版只读「在电脑端处理」；`secure_input` 永不上手机 | `:core:conversation` 只读卡；M3 后另立 `:feature:approval`，只做 `decision`（5.2.6） |
| 登录页不放 GitHub；注册/找回沿用 main `Account.kt` 已在用接口 | `:feature:auth` + `:core:network` 账号服务「已存在」组（5.5.2） |
| DSH 跟桌面开关走；手机可管理技能 | Agent 列表以服务端为准，不写死；新增 `:feature:skills`（5.1、5.2.5） |
| `/assistants` 与桌面「主助理」是同一实体 | `AssistantRepository` 不在端上造主助理（5.2.5；来源见 5.5.2 待确认项） |
| 大文本粘贴三条规则 | `LargePastePolicy` 归 `:feature:composer-api`（5.2.2） |
| 画布用设计工作室预览 HTML 做对照测试 | `:feature:create-design` 对照测试 + `:core:testing` 夹具（5.10） |
| 性能阈值只跟踪不阻断 | `:benchmark` 作业 `continue-on-error`（5.10） |
| 首版范围（2026-12-02 用户经 @产品 确认）：云端不提供 Agent 和模型；账号服务不调用模型，只负责推送、账号级连接器、中转、任务排队；执行始终在电脑上 | DTO/接口按「Flux 后端 / 账号服务」两个来源登记；账号服务新增部分标「待账号服务方案」（5.5.2）；数据层预留 `ComputerPresenceRepository`、`QueuedTaskRepository`（5.2.7） |
| 电脑不在线：需要模型的任务进队列，电脑上线后执行，完成后推送；不需要模型的功能离线可用 | 能力分级 `Capability.NEEDS_COMPUTER / LOCAL`；入口统一提示「电脑不在线，开机后自动处理」；对话列表显示排队状态并可取消（5.2.7） |
| 不用平台模型密钥，不托管用户密钥 | 账号服务 DTO 不得含密钥字段；密钥只存电脑上的 Flux 后端（扫描 BAN-HOSTED-KEY，5.9） |

---

## 5.1 模块结构

### 5.1.1 总体规则

1. 包名根：`top.qiuli55.flux.mobile`。每个模块的 `namespace` = 包名根 + 模块路径，`-` 去掉、`:` 换成 `.`，例如 `:feature:create-design` → `top.qiuli55.flux.mobile.feature.createdesign`。`applicationId` 保持 `top.qiuli55.flux.mobile`，`minSdk = 26`。
2. 模块分四层，只允许**从上往下**依赖：

```
:app ──────────────► 全部 :feature:* 与 :core:*（只做装配）
:feature:*  ───────► :feature:*-api、:core:*（受 5.1.4 白名单限制）
:feature:*-api ────► :core:model、:core:common（纯接口与数据类，不含实现）
:core:*  ──────────► 更底层的 :core:*（见 5.1.3 依赖表）
```

3. **功能模块之间不能互相依赖**（`:feature:a` → `:feature:b` 一律禁止）。需要跨功能复用时，二选一：
   - 只需要「接口 + 数据类」：放进提供方的 `:feature:xxx-api`，实现由 `:app` 在依赖注入里绑定；
   - 需要共享实现（组件、状态机）：下沉成 `:core:xxx`，归原提供方包拥有（如 `:core:conversation` 归 FE-07）。
4. 功能模块不得直接依赖 `:core:network`、`:core:database`、`:core:datastore`；只通过 `:core:data` 的仓库接口拿 `:core:model` 领域类型（审阅 5.2 末条：不向功能层暴露 DTO 或 Room 实体）。
5. 依赖注入：**Hilt（KSP）**（已裁定）。理由：20+ 模块、api/impl 绑定、WorkManager/FCM 服务注入都需要；手写容器在多人并行时会集中冲突到 `:app`。
6. 版本目录：`gradle/libs.versions.toml` 唯一管理依赖版本，禁止在模块里写字面版本；禁止动态版本（`+`）。
7. 构建约定插件放 `build-logic/convention`（included build），模块只写 `plugins { id("flux.android.feature") }` 和自己的依赖：

| 插件 id | 用途 |
|---|---|
| `flux.android.application` | 只给 `:app`：签名门禁（5.7）、R8、版本号读取、`resourcePrefix` 不适用 |
| `flux.android.library` | 所有 Android 库：compileSdk/minSdk、JDK 17、`resourcePrefix` 强制、lint 基线 |
| `flux.android.compose` | 启用 Compose + BOM |
| `flux.android.feature` | = library + compose + Hilt + 5.1.4 依赖白名单检查 + 默认依赖（designsystem、navigation、model、data、config、common） |
| `flux.android.room` | 只给 `:core:database`：Room + KSP + schema 导出目录 |
| `flux.jvm.library` | 纯 Kotlin 模块（`:core:model`、`:core:common`、`*-api`） |
| `flux.android.test` | `:benchmark`、截图测试 |

### 5.1.2 模块清单

| 模块 | 职责 | 拥有包 | 类型 |
|---|---|---|---|
| `:app` | `Application`、`MainActivity`、导航宿主装配（把各 `FeatureEntry` 注册进 `:core:navigation`）、DI 根与 api→impl 绑定、`AndroidManifest.xml`（权限、深链、分享入口）、`res/xml`（备份、网络安全） | FE-00 | application |
| `build-logic` | 约定插件、签名门禁、模块图检查、令牌代码生成任务 | FE-00 | included build |
| `:core:common` | 纯 Kotlin：`Outcome`/错误基类、协程调度器、`Clock`、ID 生成（`ClientMessageId`、`OperationId`）、日志接口（脱敏实现在 `:core:network`） | FE-00 | jvm |
| `:core:platform` | Android 工具：`FLAG_SECURE` 工具函数（07 FE-00 第 8 项）、`StrictMode`/LeakCanary 调试接入、权限请求封装（只含 `RECORD_AUDIO`、`CAMERA`、`POST_NOTIFICATIONS`）、触感常量的系统调用层 | FE-00 | library |
| `:core:model` | 领域模型（05 第 2 节）：`Known<T>`、账号设备、执行设置、对话、消息（含 `MessagePayload` 全部类型）、附件、助理、创作、密钥订阅连接器、技能、通知；`productState()` 纯函数 | FE-04 | jvm |
| `:core:designsystem` | 颜色/字体/形状/间距/动效/图标令牌、`FluxTheme`、01 第 6 节全部组件（输入区 6.8 只做外观与插槽，消息流 6.10 只做静态外观）、组件展示页（debug） | FE-01 | library+compose |
| `:core:navigation` | 路由表（48 + 新增）、参数校验、`FeatureEntry`、导航宿主 API、返回栈与「替换/入栈」、`UnsavedChangesGuard`、登录门槛 `next`、深链解析与 `DeepLinkHandler` 注册表、通知点击返回栈、分享入口转交 | FE-02 | library+compose |
| `:core:network` | 两个 OkHttp 客户端（账号服务 `{cloud}`、Flux 后端 `{base}`）、信封解码、错误模型、鉴权拦截器与 `ReplayPolicy`、SSE、上传下载、**全部 DTO 与 API 方法**、端点登记表 `EndpointCatalog`（含来源标记）、脱敏日志 | FE-03 | library |
| `:core:database` | Room + SQLCipher：`FluxDatabase`、21 张表的实体与 DAO、**迁移与版本号**、schema JSON | FE-04 | library |
| `:core:datastore` | DataStore：`flux_app`、`flux_session`、`flux_account_{hash}`；**偏好键登记表**；0.9.x 旧数据迁移（05 第 13 节） | FE-04 | library |
| `:core:security` | Keystore（`flux.session.v1`、`flux.db.wrap.v1`）、`TokenStore`、数据库口令、PKCE（迁自 `Pkce.kt`） | FE-04 | library |
| `:core:config` | 远程配置 `client_config` 读取/缓存/默认值、`FeatureFlags` 接口、调试设置（手动服务器地址只在 debug 源集中存在） | FE-04 | library |
| `:core:data` | 仓库接口与实现、读取模式与写入合并（05 第 4 节）、待发送队列执行器（05 第 9 节）、DTO→领域映射、账号切换与退出清除 | FE-04 框架；领域子包见 5.3 | library |
| `:core:conversation` | 可复用消息流（`MessageTimeline`）、消息发送/回复/对话状态机、审批类消息只读卡；供 `:feature:chat-thread`、`:feature:assistant` 共用（07 FE-07 第 9 项） | FE-07 | library+compose |
| `:core:editing` | 创作编辑与保存状态机（03 第 15 节）、预览页框架、版本冲突处理；供三个创作模块共用（07 FE-11 第 4 项） | FE-11 | library+compose |
| `:core:push` | FCM 接入（`FirebaseMessagingService`、令牌、data message 校验与去重）、通知渠道、**无 GMS 兜底**（本地提醒闹钟、开机重调度、WorkManager 定期拉未读、前台拉取） | FE-19 | library |
| `:core:update` | 应用内检查更新（迁自 `update/*`），`latest.json` 读取后把 `client_config` 交给 `:core:config` | FE-20 | library |
| `:core:testing` | 测试夹具：MockWebServer 样例（QA-01 录制）、假仓库、测试 DI 模块、设计对照夹具（5.10） | QA-01 | library（仅 testImplementation） |
| `:core:screenshot-testing` | 截图测试框架与基线（Roborazzi/Paparazzi 二选一，QA-04 定） | QA-04 | library（仅测试） |
| `:feature:auth` | 登录、注册、验证码、找回与重置、账号安全入口（`auth/*`、`me/security*`） | FE-05 | feature |
| `:feature:chat-home` | 对话一级页（`chat/home`）、「助理」入口卡 | FE-06 | feature |
| `:feature:chat-thread` | 普通单聊（`chat/thread/new`、`chat/thread/{taskId}`）、新建对话、停止、重命名、删除 | FE-07 | feature |
| `:feature:composer-api` | `Composer` 公开接口、`ExecutionSelectionReader`、`VoiceSlot`、`AttachmentIntake`、`LargePastePolicy`（5.2.2） | FE-08 | jvm/compose-runtime-only |
| `:feature:composer` | 输入区实现、执行设置浮层、`+` 菜单、附件与大文本转文件 | FE-08 | feature |
| `:feature:voice` | 端侧语音：whisper.cpp（JNI）+ 内置模型；系统端侧识别作为加速路径；实现 `VoiceSlot` | FE-09 | feature |
| `:feature:assistant` | 助理空间（`assistant/*`）、助理切换浮层、项目助理新建 | FE-10 | feature |
| `:feature:create` | 创作一级页（`create/home`）与文档（`create/doc/*`） | FE-11 | feature |
| `:feature:create-design` | 设计画布预览与轻量编辑（`create/design/*`），原生渲染器 | FE-12 | feature |
| `:feature:create-page` | 交互页面预览与轻量编辑（`create/page/*`），WebView 隔离 | FE-13 | feature |
| `:feature:organize` | 素材整理与系统分享（`organize/*`） | FE-14 | feature |
| `:feature:browser` | 内置浏览器与网页提取（`browser`、`browser/extract*`） | FE-15 | feature |
| `:feature:me` | 我的首页、外观、订阅、「输入与语音」页（`me/home`、`me/appearance`、`me/subscriptions*`、新增 `me/input`） | FE-16 | feature |
| `:feature:connectors` | 连接器（`me/connectors*`），GitHub 授权只在这里 | FE-17 | feature |
| `:feature:keys` | 模型与密钥（`me/keys*`） | FE-18 | feature |
| `:feature:skills` | **技能管理**（拟新增 `me/skills`、`me/skills/{skillId}`）；技能「使用」仍在 `:feature:composer` 的 `+` 菜单 | FE-21（已裁定） | feature |
| `:feature:notifications` | 提醒与通知页（`me/notifications*`）；推送通道本身在 `:core:push` | FE-19 | feature |
| `:feature:approval` | **预留，M3 后另立包**：只做 `decision` 的批准/拒绝；首版不建模块 | 待立包 | — |
| `:benchmark` | Macrobenchmark 与 Baseline Profile | FE-20 | test |
| `:legacy` | **过渡期**：旧 `:app` 中暂未迁走的代码，只供参考与搬运，`:app` 不依赖它，M1 结束删除（5.4） | FE-00 | library |

### 5.1.3 `:core:*` 之间的依赖方向

| 模块 | 允许依赖 |
|---|---|
| `:core:common`、`:core:model` | 无（`:core:model` → `:core:common`） |
| `:core:designsystem` | `:core:common`（**不依赖** `:core:model`，组件只收原始类型/自身数据类） |
| `:core:platform` | `:core:common` |
| `:core:navigation` | `:core:common`、`:core:model`（路由参数类型）、`:core:designsystem`（底栏、页头） |
| `:core:security` | `:core:common` |
| `:core:network` | `:core:common`、`:core:security`（只取 `AuthTokenProvider` 接口） |
| `:core:database`、`:core:datastore` | `:core:common`、`:core:security` |
| `:core:config` | `:core:common`、`:core:datastore` |
| `:core:data` | `:core:model`、`:core:network`、`:core:database`、`:core:datastore`、`:core:security`、`:core:config`、`:core:common` |
| `:core:conversation`、`:core:editing` | `:core:data`、`:core:model`、`:core:designsystem`、`:core:navigation`、`:core:config`、`:core:common`、`:feature:composer-api`（仅 conversation） |
| `:core:push` | `:core:data`、`:core:navigation`、`:core:config`、`:core:platform` |
| `:core:update` | `:core:network`、`:core:config`、`:core:datastore` |

禁止环。`:core:data` 是唯一能看见 DTO 与 Room 实体的业务层。

### 5.1.4 功能模块依赖白名单

`flux.android.feature` 默认只允许：`:core:common`、`:core:model`、`:core:designsystem`、`:core:navigation`、`:core:data`、`:core:config`、`:core:platform`、任意 `:feature:*-api`，以及按需的 `:core:conversation`（FE-07、FE-10）、`:core:editing`（FE-11–FE-13）。白名单外的依赖由 `build-logic` 的 `checkModuleGraph` 任务在 CI 失败，并列入 SR-03 审查项。

### 5.1.5 `:feature:create` 与 `:feature:me` 的拆分

07 原文让 FE-11/12/13 共用 `:feature:create`、FE-16/17/18 共用 `:feature:me`，并行时必然改同一批文件。拆法：

| 原模块 | 拆成 | 共享部分去哪 |
|---|---|---|
| `:feature:create` | `:feature:create`（FE-11，`create/home` + `create/doc/*`）、`:feature:create-design`（FE-12）、`:feature:create-page`（FE-13） | 编辑保存状态机、预览页框架、冲突处理下沉 `:core:editing`（FE-11 拥有）；列表卡片里的设计稿/页面缩略图组件留在 `:feature:create`，只依赖 `:core:data` 的缩略图仓库，不依赖另两个模块 |
| `:feature:me` | `:feature:me`（FE-16，首页/外观/订阅/输入偏好）、`:feature:connectors`（FE-17）、`:feature:keys`（FE-18）；另加 `:feature:skills`（技能管理新包） | 「我的」首页的入口行只用路由常量跳转，不引用其他模块的类；红点/状态摘要通过 `:core:data` 仓库读取（例如 `ConnectorRepository.observeAttentionCount()`） |

`create/home` 的 `+` 菜单与卡片点击只跳路由，`me/home` 同理——跨模块只靠路由名，不靠类引用。

---

## 5.2 跨包接口约定

FE-00 在骨架 PR 里先写下列接口的**签名 + 假实现**（`Fake*` 放 `:core:testing`），功能包据此并行开工；之后接口改动必须由拥有包发 PR、调用方包负责人审。

### 5.2.1 `FeatureEntry`（`:core:navigation`，FE-02）

```kotlin
interface FeatureEntry {
    val routes: Set<FluxRoute.Spec>            // 本模块拥有的路由，必须是 FluxRoutes 中已登记的
    fun NavGraphBuilder.register(nav: FluxNavigator)
    val deepLinkHandlers: List<DeepLinkHandler> get() = emptyList()   // 如 FE-17 的 github-link/connector-link
}
```

每个功能模块恰好提供一个 `FeatureEntry`，通过 Hilt `@IntoSet` 交给 `:app`。启动时校验：每个登记路由有且只有一个拥有模块，否则调试构建崩溃、测试失败。

### 5.2.2 `Composer`（`:feature:composer-api`，FE-08 拥有；外观插槽在 `:core:designsystem`，FE-01）

```kotlin
// 作用域：决定草稿、执行设置、附件归属（05 第 3.6、3.8 节 scope_key）
sealed interface ComposerScope {
    data object NewThread : ComposerScope
    data class Thread(val taskId: String) : ComposerScope
    data class Assistant(val assistantId: String) : ComposerScope   // 主助理与项目助理各一份
    data class ShareIntake(val sessionId: String) : ComposerScope   // FE-14
}

enum class SendTarget { AGENT, ASSISTANT }                           // 发送时 target=agent|assistant

data class ComposerConfig(
    val scope: ComposerScope,
    val target: SendTarget,
    val allowAttachments: Boolean = true,
    val allowVoice: Boolean = true,
    val allowSkills: Boolean = true,          // 还要叠加 features.skills
    val allowConnectors: Boolean = true,      // 还要叠加 features.request_connectors
    val showExecutionChips: Boolean = true,   // 执行设置芯片行在输入框上方
    val placeholder: String? = null,
)

data class ComposerSubmission(
    val text: String,
    val attachments: List<AttachmentRef>,     // 已上传的服务端引用；上传中不允许提交
    val execution: ExecutionSnapshot,         // Agent、来源（账号/密钥栏）、模型、思考档位 none/low/medium/high
    val skill: SkillRef?,
    val connectors: List<ConnectorRef>,
    val clientMessageId: ClientMessageId,     // 提交瞬间生成（UUIDv4），重试沿用同一个
)

sealed interface SendBlockReason {            // 03 第 7.3、8.1 节
    data object Empty : SendBlockReason
    data object UploadInProgress : SendBlockReason
    data class AttachmentFailed(val localId: String) : SendBlockReason
    data class SourceInvalid(val sourceKey: String) : SendBlockReason   // 定位到失效栏
}

data class ComposerUiState(
    val canSend: Boolean,
    val blockReason: SendBlockReason?,
    val pendingExecutionChange: Boolean,      // 「下一轮生效」
    val isTurnRunning: Boolean,               // 由宿主告知
)

interface ComposerController {
    val state: StateFlow<ComposerUiState>
    fun prefill(text: String)                 // 如「接着干」
    fun restore(submission: ComposerSubmission)   // 宿主发送失败且用户选择「改了再发」
    fun onSubmissionAccepted(id: ClientMessageId) // 宿主确认已入待发送队列后，composer 才清草稿
    fun setTurnRunning(running: Boolean)
}

interface ComposerFactory {
    fun controller(config: ComposerConfig): ComposerController
    @Composable fun Composer(
        controller: ComposerController,
        onSubmit: (ComposerSubmission) -> Unit,   // 只产出内容 + 执行设置快照；发送本身归宿主（FE-07/FE-10/FE-14）
        onStopTurn: (() -> Unit)?,                // 宿主不支持时为 null
        modifier: Modifier = Modifier,
    )
}

interface ExecutionSelectionReader {           // FE-07 显示切换状态行、FE-10 分助理保存
    fun observe(scope: ComposerScope): Flow<ExecutionSelection>
    suspend fun snapshot(scope: ComposerScope): ExecutionSnapshot
}

interface VoiceSlot {                          // FE-09 实现；不可用时 Composer 隐藏入口
    val availability: StateFlow<VoiceAvailability>
    @Composable fun Trigger(onTranscript: (String) -> Unit, enabled: Boolean)
}

interface AttachmentIntake {                   // FE-14 把分享来的文件交给输入区
    suspend fun stage(scope: ComposerScope, uris: List<Uri>): List<StagedAttachment>
}
```

**大文本粘贴 `LargePastePolicy`**（同在 `:feature:composer-api`，由 FE-08 实现）三条规则全部生效，缺一不可：

1. **不止一行**：粘贴内容字数超过阈值 `large_text_threshold`（远程配置，内置默认 8000，服务端放宽后 10000）**且包含换行**，才转为文件附件；单行长文本不转。
2. **改回输入框**：转成的文件卡提供「改回输入框」，把原文放回输入框（超过正文上限时给出提示，不截断不丢弃）。
3. **始终直接粘贴**：「我的」里提供开关，打开后永不自动转文件。偏好键 `paste.always_inline`，存 `flux_app`（设备级），归 FE-16 页面、FE-04 登记键名，FE-08 读取。

附件上限（5 个 / 50 MiB）时仍按 02:261：不丢弃粘贴内容。

**组件外观与行为的分界**：`:core:designsystem` 提供 `ComposerSurface(chipsSlot, attachmentsSlot, field, trailing)` 等无状态外观；任何状态、草稿、上传、执行设置逻辑只在 `:feature:composer`。宿主页面只拿 `ComposerFactory`，不得直接拼 `ComposerSurface`。

### 5.2.3 网络重放 `ReplayPolicy`（`:core:network`，FE-03）

- 收到 401：鉴权拦截器强制续期一次（并发只续一次）。之后：
  - `GET`：重发一次；
  - 写请求：**默认不重发**，直接把「需要重新执行」交给调用方；
  - 唯一例外是标了 `ReplayPolicy.ONCE_AFTER_REFRESH` 的「发送消息」端点（`POST /tasks` 首条消息、`/tasks/{id}/messages`、`/continue`、`/start` 中携带用户消息的那几个），且请求体必须带 `client_message_id`、请求头带同值 `Idempotency-Key`，否则构建期单测失败。
- `ReplayPolicy` 只能在 `EndpointCatalog` 里声明，调用处不能覆盖。04 第 1.4 节「强制续期并重发一次」的旧文字以此为准（请 croli 同步改规格）。

### 5.2.4 其他跨包接口

| 接口 | 模块 / 拥有 | 用途 |
|---|---|---|
| `FluxNavigator`、`FluxRoutes`、`FluxRoute.Spec` | `:core:navigation` / FE-02 | 跳转、替换、带结果返回；路由常量唯一来源 |
| `UnsavedChangesGuard` | `:core:navigation` / FE-02 | 页面声明「有未保存修改」，统一离开前确认 |
| `DeepLinkHandler`、`NotificationRouteBuilder`、`ShareIntakeRouter` | `:core:navigation` / FE-02 | 深链（只打开页面不执行动作）、通知点击返回栈（FE-19 调用）、分享入口转交（FE-14 实现页面） |
| `FeatureFlags` | `:core:config` / FE-04 | 读 `features.*`；开关只能隐藏未就绪入口 |
| `ThemeController` | `:core:designsystem` 接口 / FE-01；持久化实现在 `:core:datastore` / FE-04 | 跟随系统 / 浅色 / 深色，切换不重建 Activity |
| `MessageTimeline`、`ConversationStateMachine` | `:core:conversation` / FE-07 | 单聊、主助理、项目助理、读历史共用 |
| `EditSession`、`PreviewScaffold` | `:core:editing` / FE-11 | 文档、画布、交互页面共用的编辑保存与冲突 |
| `SecureScreen`（`FLAG_SECURE`） | `:core:platform` / FE-00 | FE-05、FE-17、FE-18 调用 |
| 仓库接口（`TaskRepository`、`AssistantRepository`、`ArtifactRepository`、`SkillRepository`、`AgentCatalogRepository`、`ComputerPresenceRepository`、`QueuedTaskRepository`……） | `:core:data` / 领域子包拥有者（5.3） | 只暴露 `:core:model` 类型 |

### 5.2.5 与桌面端一致的实体约定

- **执行 Agent 列表不写死**：`AgentCatalogRepository` 以服务端返回为准（`/agents` + `/agent-capabilities`，BE-03 的 `/execution/catalog` 就绪后改为它）。DSH 在桌面端开关（后端 `dsh_enabled`）打开时出现，关闭时不出现；端上不得出现「五个 Agent」常量。思考档位复用 main 的 `GET /api/v1/agent-runtime/thinking` 与 `POST /api/v1/tasks/{id}/thinking-level`，枚举 `none / low / medium / high`，未知值走 `Unknown(raw)`。
- **主助理**：`AssistantRepository.mainAssistant()` 只读取/获取服务端唯一主助理（与桌面 Web 工作台「主助理」页、Supervisor 同一实体），端上不创建第二个、不缓存为「本机主助理」。助理**元数据**以账号服务为唯一来源（接口待账号服务方案）；**过渡期先调用 Flux 后端**现有接口，切换只改 `EndpointCatalog` 的来源，不改仓库接口；助理的**执行**始终在电脑上。
- **技能**：使用（`+` 菜单）归 FE-08；管理（列表、启停、详情）归 `:feature:skills`；共用 `SkillRepository`（`:core:data/skill`，归FE-21，FE-08 只读）。

### 5.2.6 审批类消息

- `decision`、`plan_card`、`secure_input`：`:core:conversation` 渲染只读系统状态行 + 不可点的「在电脑端处理」（01:1063）。首版 `:core:network` 不生成任何批准/拒绝/提交安全输入的 API 方法。
- M3 后的审批包只允许为 `decision` 新增批准/拒绝；`secure_input` 永远不提供输入控件、不提供提交接口（扫描规则 BAN-SECURE-INPUT）。

---

### 5.2.7 电脑在线状态与排队任务（数据层预留，接口待账号服务方案）

首版范围：云端不提供 Agent 和模型，账号服务不调用模型，只负责推送、账号级连接器、中转、任务排队。所有需要模型的执行都在用户电脑上的 Flux 后端完成；电脑不在线时，任务先进账号服务的队列，电脑上线后由电脑取走执行，完成后推送通知。不用平台模型密钥，也不托管用户密钥。

**能力分级**（`:core:model`，FE-04）：

| 级别 | 含义 | 首版功能 |
|---|---|---|
| `Capability.LOCAL` | 不需要电脑、不需要模型，电脑离线（甚至手机离网）也能用 | 导入文件（分享、选择器）、已缓存创作的预览、轻量编辑（存本地编辑草稿，保存操作进 `pending_operations` 待同步）、本地提醒、通知列表（已缓存部分）、输入框与表单草稿、网页阅读与本地正文提取 |
| `Capability.NEEDS_COMPUTER` | 需要模型或电脑上的数据，电脑不在线时进入排队 | 发送消息/新建对话、主助理与项目助理对话、素材整理生成、网页提取后的「生成创作」、运行中切换 Agent/模型 |

每个入口在 `FeatureEntry` 或按钮级别声明自己的级别；`NEEDS_COMPUTER` 入口在电脑不在线时**不禁用**，而是照常提交进队列，并显示统一提示「电脑不在线，开机后自动处理」（字符串只在 `:core:designsystem` 定义一次：`ds_computer_offline_queued`，组件 `ComputerOfflineNotice`）。

**仓库接口**（`:core:data`，FE-00 骨架里写签名 + `Fake*`；实现待账号服务方案）：

```kotlin
// data/presence —— 归 FE-04（框架），FE-06 共同审
interface ComputerPresenceRepository {
    /** 当前账号下执行设备（用户电脑）的在线状态；多台电脑时按选中设备。 */
    fun observe(): Flow<ComputerPresence>
    suspend fun refresh(): Outcome<ComputerPresence>
}
data class ComputerPresence(
    val deviceId: String?,
    val state: PresenceState,          // ONLINE / OFFLINE / UNKNOWN（网络不通、接口未就绪）
    val lastSeenAt: Instant?,
    val source: PresenceSource,        // ACCOUNT_SERVICE（目标）/ RELAY_PROBE（过渡：经中转探测 Flux 后端 /health）
)

// data/queue —— 归 FE-07，FE-06（列表展示）、FE-10、FE-14 共同审
interface QueuedTaskRepository {
    fun observeQueue(): Flow<List<QueuedTask>>                  // 对话列表与助理空间显示排队状态
    fun observe(queueId: String): Flow<QueuedTask?>
    suspend fun enqueue(request: QueuedTaskRequest): Outcome<QueuedTask>   // 只在电脑不在线时由发送路径调用
    suspend fun cancel(queueId: String): Outcome<Unit>          // 用户可取消；已被电脑取走的返回「已开始执行，去对话里停止」
}
data class QueuedTask(
    val queueId: String,
    val kind: QueuedTaskKind,          // SEND_MESSAGE / NEW_THREAD / ASSISTANT_MESSAGE / ORGANIZE / EXTRACT_TO_CREATION / Unknown(raw)
    val state: QueuedTaskState,        // QUEUED / DISPATCHED / RUNNING / DONE / FAILED / CANCELLED / Unknown(raw)
    val taskId: String?,               // 电脑取走后对应的对话 ID
    val title: String,
    val clientMessageId: ClientMessageId?,   // 与发送消息同一幂等键，电脑侧去重
    val createdAt: Instant,
    val updatedAt: Instant,
)
```

规则：

1. **发送路径**（FE-07/FE-10/FE-14）：先看 `ComputerPresence`。`ONLINE` → 走 Flux 后端（经中转）；`OFFLINE` → `enqueue`；`UNKNOWN` → 先按 `ONLINE` 尝试，连接失败（中转报设备离线）再 `enqueue`，同一个 `clientMessageId` 保证不重复执行。
2. 队列项在对话列表（`chat/home`，FE-06）和对应助理里显示「排队中 · 电脑开机后自动处理」，提供「取消」；取消走 `QueuedTaskRepository.cancel`，本地先标「取消中」，失败回滚。
3. 完成通知走账号服务推送（`:core:push`）；无 GMS 时由定期拉未读兜底发现完成。
4. 本地表：队列镜像存 `queued_tasks`（新表，需在 `MIGRATIONS.md` 占号，FE-04 审），只作缓存，权威状态在账号服务。
5. 端点：`GET /presence`、`GET/POST /queue`、`POST /queue/{id}/cancel` 等路径**均为占位**，在 `EndpointCatalog` 中标 `PENDING_ACCOUNT_SERVICE`（待账号服务方案），接口未就绪前 `ComputerPresenceRepository` 用 `RELAY_PROBE` 过渡，`QueuedTaskRepository` 只返回本地 `pending_operations` 中待发送的消息，不提供跨设备队列。
6. 不需要模型的写操作（创作轻量编辑保存、通知已读等）不进账号服务队列，留在本地 `pending_operations`，电脑/网络恢复后按 05 第 9 节执行；需要模型的才进队列。

---

## 5.3 文件归属与改动规则

### 5.3.1 唯一归属表

| 对象 | 唯一归属模块 | 拥有包 | 命名 / 编号规则 |
|---|---|---|---|
| 路由 | `:core:navigation`（`FluxRoutes.kt`） | FE-02 | 见 5.5.1 |
| DTO 与 API 方法、端点登记 | `:core:network` | FE-03 | 见 5.5.2 |
| Room 实体、DAO、迁移与数据库版本号 | `:core:database` | FE-04 | 见 5.5.3 |
| DataStore 偏好键 | `:core:datastore`（`PrefKeys.kt` + `PREFS.md`） | FE-04 | 见 5.5.4 |
| 远程配置键、功能开关 | `:core:config`（`ConfigKeys.kt`） | FE-04 | `snake_case`；开关统一 `features.<名>`，默认 false |
| 颜色、字体、形状、间距、动效、图标令牌 | `:core:designsystem` | FE-01 | 见 5.6 |
| 领域模型 | `:core:model` | FE-04 | 与 05 第 2 节同名；服务端枚举 = 已知值 + `Unknown(raw)` |
| 字符串资源 | 各模块自己的 `res/values/strings.xml` | 各模块拥有包 | 见 5.8 |
| `settings.gradle.kts`、`libs.versions.toml`、`build-logic/`、`:app`、Manifest、CI 工作流、`CODEOWNERS` | 根 / `:app` | FE-00 | 改动必须由 FE-00 负责人审 |
| 签名与发布构建 | `build-logic` 签名门禁 | FE-00 建立，FE-20 维护 | 见 5.7 |

其他包要改上表对象：**提需求或提 PR，由拥有包负责人审**，不得在自己的功能 PR 里顺手改。

### 5.3.2 `:core:data` 领域子包归属

`:core:data` 的框架（读取模式、合并规则、待发送队列、离线判定、账号切换清除）归 FE-04；各领域子包由对应功能包拥有，FE-04 共同审：

| 子包 | 拥有包 |
|---|---|
| `data/auth`、`data/device` | FE-05 |
| `data/presence`（电脑在线状态） | FE-04（FE-06 共同审） |
| `data/task`、`data/message`、`data/queue`（排队任务） | FE-07（`queue` 由 FE-06、FE-10、FE-14 共同审） |
| `data/execution`、`data/attachment` | FE-08 |
| `data/assistant` | FE-10 |
| `data/artifact`、`data/design` | FE-11（`design` 写入部分 FE-12 共同审） |
| `data/organize` | FE-14 |
| `data/extract` | FE-15 |
| `data/subscription`、`data/profile` | FE-16 |
| `data/connector` | FE-17 |
| `data/key` | FE-18 |
| `data/skill` | FE-21 |
| `data/notification` | FE-19 |

### 5.3.3 CODEOWNERS 草稿

仓库目前没有 `.github/CODEOWNERS`，而且所有开发 bot 用同一个 GitHub 账号推送，CODEOWNERS 无法单独强制「别的 bot 审」。做法：

1. 仍写 `CODEOWNERS`（GitHub 层面要求负责人账号审），负责人暂时都是 `@qiuli55`，每段用注释写明拥有包；
2. 同目录放 `apps/mobile-controller/OWNERS.md`（包 → 负责 bot 的映射，产品维护）；
3.（已裁定）CI 加 `scripts/mobile/check_owners.py`：PR 改到不属于 PR 标题所写包的路径时，必须带 `owner-ok:<包号>` 标签，否则失败。SR-03 复核。

草稿（FE-00 骨架 PR 时落盘到 `.github/CODEOWNERS`，以下只列移动端段）：

```
# ===== Flux Android App（apps/mobile-controller）=====
# 负责人映射见 apps/mobile-controller/OWNERS.md；后写的规则覆盖先写的。
/apps/mobile-controller/                                         @qiuli55  # FE-00 兜底
/apps/mobile-controller/settings.gradle.kts                      @qiuli55  # FE-00
/apps/mobile-controller/gradle/                                  @qiuli55  # FE-00
/apps/mobile-controller/build-logic/                             @qiuli55  # FE-00（签名门禁 FE-20 共同审）
/apps/mobile-controller/app/                                     @qiuli55  # FE-00
/.github/workflows/mobile-android.yml                            @qiuli55  # FE-00
/apps/mobile-controller/core/common/                             @qiuli55  # FE-00
/apps/mobile-controller/core/platform/                           @qiuli55  # FE-00
/apps/mobile-controller/core/designsystem/                       @qiuli55  # FE-01
/apps/mobile-controller/core/navigation/                         @qiuli55  # FE-02
/apps/mobile-controller/core/network/                            @qiuli55  # FE-03
/apps/mobile-controller/core/model/                              @qiuli55  # FE-04
/apps/mobile-controller/core/database/                           @qiuli55  # FE-04（迁移编号）
/apps/mobile-controller/core/datastore/                          @qiuli55  # FE-04
/apps/mobile-controller/core/security/                           @qiuli55  # FE-04（SR-01 共同审）
/apps/mobile-controller/core/config/                             @qiuli55  # FE-04
/apps/mobile-controller/core/data/                               @qiuli55  # FE-04 框架
/apps/mobile-controller/core/data/src/main/kotlin/**/data/auth/         @qiuli55  # FE-05
/apps/mobile-controller/core/data/src/main/kotlin/**/data/task/         @qiuli55  # FE-07
/apps/mobile-controller/core/data/src/main/kotlin/**/data/queue/        @qiuli55  # FE-07（FE-06/FE-10/FE-14 共同审）
/apps/mobile-controller/core/data/src/main/kotlin/**/data/presence/     @qiuli55  # FE-04（FE-06 共同审）
/apps/mobile-controller/core/data/src/main/kotlin/**/data/execution/    @qiuli55  # FE-08
/apps/mobile-controller/core/data/src/main/kotlin/**/data/assistant/    @qiuli55  # FE-10
/apps/mobile-controller/core/data/src/main/kotlin/**/data/artifact/     @qiuli55  # FE-11
/apps/mobile-controller/core/data/src/main/kotlin/**/data/connector/    @qiuli55  # FE-17
/apps/mobile-controller/core/data/src/main/kotlin/**/data/key/          @qiuli55  # FE-18
/apps/mobile-controller/core/data/src/main/kotlin/**/data/skill/        @qiuli55  # FE-21
/apps/mobile-controller/core/data/src/main/kotlin/**/data/notification/ @qiuli55  # FE-19
/apps/mobile-controller/core/conversation/                       @qiuli55  # FE-07
/apps/mobile-controller/core/editing/                            @qiuli55  # FE-11
/apps/mobile-controller/core/push/                               @qiuli55  # FE-19
/apps/mobile-controller/core/update/                             @qiuli55  # FE-20
/apps/mobile-controller/core/testing/                            @qiuli55  # QA-01
/apps/mobile-controller/core/screenshot-testing/                 @qiuli55  # QA-04
/apps/mobile-controller/feature/auth/                            @qiuli55  # FE-05
/apps/mobile-controller/feature/chat-home/                       @qiuli55  # FE-06
/apps/mobile-controller/feature/chat-thread/                     @qiuli55  # FE-07
/apps/mobile-controller/feature/composer-api/                    @qiuli55  # FE-08（改签名需 FE-07/FE-10/FE-14 审）
/apps/mobile-controller/feature/composer/                        @qiuli55  # FE-08
/apps/mobile-controller/feature/voice/                           @qiuli55  # FE-09
/apps/mobile-controller/feature/assistant/                       @qiuli55  # FE-10
/apps/mobile-controller/feature/create/                          @qiuli55  # FE-11
/apps/mobile-controller/feature/create-design/                   @qiuli55  # FE-12
/apps/mobile-controller/feature/create-page/                     @qiuli55  # FE-13
/apps/mobile-controller/feature/organize/                        @qiuli55  # FE-14
/apps/mobile-controller/feature/browser/                         @qiuli55  # FE-15
/apps/mobile-controller/feature/me/                              @qiuli55  # FE-16
/apps/mobile-controller/feature/connectors/                      @qiuli55  # FE-17
/apps/mobile-controller/feature/keys/                            @qiuli55  # FE-18
/apps/mobile-controller/feature/skills/                          @qiuli55  # FE-21
/apps/mobile-controller/feature/notifications/                   @qiuli55  # FE-19
/apps/mobile-controller/benchmark/                               @qiuli55  # FE-20
/apps/mobile-controller/legacy/                                  @qiuli55  # FE-00（只删不加）
/apps/mobile-controller/docs/ENGINEERING.md                      @qiuli55  # FE-00（改约定需产品确认）
```

---

## 5.4 从 main 现状迁移的路径

### 5.4.1 现状（main `fae0571`）

- 只有一个 `:app` 模块（`settings.gradle.kts` 只 `include(":app")`），121 个 Kotlin 文件、约 3.95 万行；按 `data/`、`ui/v2/`、`ui/tasks/`、`ui/terminal/`、`ui/changes/`、`update/` 分包，最大文件 `V2Chat.kt` 2546 行、`DesignScreens.kt` 2661 行。
- 版本直接写在 `app/build.gradle.kts`，没有 `libs.versions.toml`、没有约定插件、没有 DI 框架、没有 Room。
- 版本号：**以 main 当前的 0.9.20 / versionCode 1005 为准**（已裁定，`4a1804f` 提升）。重做期间不改版本号。
- 签名：`app/build.gradle.kts:39–100` 找不到 keystore 时**回落 AGP debug 签名**，`release` 也一样；`debug` 有 keystore 时也用分发签名。
- Manifest：`network_security_config.xml` 对 `159.75.222.60`、`115.159.125.254` 放行明文；没有位置权限（保持）；有 `REQUEST_INSTALL_PACKAGES`（应用内更新，保留）。
- CI：`.github/workflows/mobile-android.yml` 只跑 `testDebugUnitTest` + 组装；无 lint、无扫描、无签名指纹校验。

### 5.4.2 分步

| 步骤 | PR | 内容 | 完成判据 |
|---|---|---|---|
| 0 | 本文档 | 约定定稿 | 产品确认 |
| 1 | FE-00-a 骨架 | 加 `build-logic`、`libs.versions.toml`（把现有版本原样迁入，不升级）、按 5.1.2 建空模块；旧 `:app` 整体改名为 `:legacy`（`com.android.library`，`:app` 不依赖它）；新 `:app` 只有空壳导航与三 Tab 占位 | `./gradlew assembleDebug testDebugUnitTest` 通过；`checkModuleGraph` 通过 |
| 2 | FE-00-b 删除与收口 | 按 07 FE-00 第 3 项删除：`V2Route.Terminals/Terminal/Changes/Diff/Confirmation/Run`、`ui/terminal/*`、`ui/changes/*`、`V2Assistant.kt`、`V2AssistantViewModel.kt`、`V2Billing.kt`、`BillingModels.kt`、`V2Memory.kt`、`V2PermissionMode.kt`、`V2BrowserHistory.kt`、`V2Interactions.kt`，连同只测这些文件的测试；输出《删除清单》 | 删除清单逐条对应 00 第 1.3 节 |
| 3 | FE-00-c Manifest 与签名 | 新 Manifest（5.7）、删明文 IP 例外、签名门禁、CI 加 lint/扫描/指纹校验 | release 无 keystore 时失败的测试通过 |
| 4 | 各基础包 | 从 `:legacy` **搬运**可复用代码到目标模块（见下表），搬一处删一处 | `:legacy` 逐步变空 |
| 5 | M1 末 | 删除 `:legacy` | `settings.gradle.kts` 不再含 `:legacy` |

可复用代码去向（其余旧代码只作参考，不搬）：

| 旧文件 | 去向 | 负责包 |
|---|---|---|
| `data/Account.kt`（login/token、exchange、mail-status、register/send-code、register/token、password/forgot、password/reset、web-session、token、oauth start） | 端点与 DTO → `:core:network` 账号服务「已存在」组；流程 → `:core:data/auth`；**删除 GitHub 登录入口** | FE-03、FE-05 |
| `data/FluxApi.kt`、`data/Models.kt`、`data/SupervisorModels.kt` | DTO → `:core:network`；领域 → `:core:model` | FE-03、FE-04 |
| `data/SettingsStore.kt`（`v1:` AES-GCM 格式）、`data/Pkce.kt` | `:core:security`；旧值迁移 → `:core:datastore`（05 第 13 节） | FE-04 |
| `data/FluxEnv.kt` | `:core:config`（手动服务器只留 debug 源集） | FE-04 |
| `data/GitHubLinkBus.kt` | `:feature:connectors`（回调形态待账号服务方案，见 5.5.2） | FE-17 |
| `update/*` | `:core:update` | FE-20 |
| `ui/v2/StreamReducer.kt` 及测试 | `:core:conversation` | FE-07 |
| `ui/v2/V2Composer*.kt` | 参考，按 5.2.2 重写进 `:feature:composer` | FE-08 |
| `ui/v2/design/*`（`DesignSpec`、`DesignPainter`、`DesignResolve`、`DesignInteract` 及测试） | `:feature:create-design` | FE-12 |
| `ui/v2/V2BrowserPolicy.kt`、`V2BrowserScreen.kt` | `:feature:browser`（去掉最近访问） | FE-15 |
| `ui/v2/V2Markdown*`/`V2RichContent.kt` | `:core:designsystem`（纯渲染部分）或 `:core:editing` | FE-01 / FE-11 |
| `ui/theme/*`、`V2Theme.kt`、`V2Components.kt` | 不搬，按纸间令牌在 `:core:designsystem` 重写 | FE-01 |
| `NetworkSecurityConfigTest.kt` | 改写为「无明文例外」测试，放 `:app` | FE-00 |

---

## 5.5 唯一归属对象的命名与编号

### 5.5.1 路由（`:core:navigation`，FE-02）

- 路由名 = 00 第 4 节路由表原文：小写、`/` 分段、首段为 `chat` / `assistant` / `create` / `organize` / `browser` / `me` / `auth`，参数用 `{camelCase}`。代码常量：`FluxRoutes.Chat.Thread`（`object`，带 `pattern`、参数类型、是否需要登录、是否显示底栏、拥有模块）。
- 三个一级页：`chat/home`（对话）、`create/home`（创作）、`me/home`（我的）。Tab 文案只在 `:core:navigation` 的字符串里定义一次：「对话」「创作」「我的」。
- 新增路由流程：拥有包提 PR 改 `FluxRoutes.kt` + 在 `docs/ROUTES.md` 登记（列：路由、拥有模块、来源规格/裁定），FE-02 审；同时请 croli 回写 00 第 4 节。
- 本次拟新增 / 调整（待产品确认）：

| 路由 | 处理 | 理由 |
|---|---|---|
| `me/skills`、`me/skills/{skillId}` | 新增，归 `:feature:skills` | C8：手机要能管理技能 |
| `me/input` | 新增「输入与语音」页，归 `:feature:me`（已裁定） | 大文本规则第 3 条「始终直接粘贴」与语音设置的入口 |
| `auth/verify-email` | 改为「输入邮箱验证码」步骤，对应 `register/send-code` → `register/token` | C3：沿用 main 已有验证码流程 |
| `auth/reset` | 参数从邮件 `token` 改为「邮箱 + 验证码 + 新密码」，对应 `password/forgot` → `password/reset` | 同上；不做邮件链接与 App Links |
| `me/security/password` | 保留路由，入口受开关隐藏，直到账号服务改动方案确认（#10 改密码） | 待账号服务 |
| 深链 `https://flux.qiuli55.top/app/reset`、`/app/verify` | 删除 | 不做邮件链接（审阅第 1 节第 13 项） |
| 任何 `group`、`terminal`、`changes`、`diff`、`run`、`billing`、`memory` 路由 | 不得存在 | 只做 1 对 1；00 第 1.3 节 |

### 5.5.2 DTO、API 与接口来源（`:core:network`，FE-03）

**两个来源，两个客户端**：

| 来源 | 客户端 | 地址 | 说明 |
|---|---|---|---|
| Flux 后端 | `FluxBackendClient` | `{base}` = `{cloud}/api/devices/{device_id}/p` + `/api/v1/...`（经账号服务中转到选中设备） | `backend/flux`；BE 包实现 |
| 账号服务 | `AccountServiceClient` | `{cloud}/api/...` | B 机账号服务；**不改代码**，直到用户/产品给出改动方案 |

**包结构**（按领域分包，来源在登记表里声明，而不是写进包名，这样某个领域换来源时 DTO 不用搬家）：

```
core/network/src/main/kotlin/top/qiuli55/flux/mobile/core/network/
  client/            FluxBackendClient、AccountServiceClient、拦截器、SSE
  catalog/           EndpointCatalog.kt（每个端点一行：编号、方法、路径、来源、状态、ReplayPolicy、开关）
  dto/<领域>/         task、message、execution、attachment、assistant、artifact、design、organize、extract、
                     connector、key、subscription、skill、notification、push、auth、device、config
  api/<领域>Api.kt    只调用 catalog 中登记过的端点
```

**命名规则**：DTO 类 `XxxDto`（响应）、`XxxRequestDto`（请求）、`XxxEventDto`（SSE 事件）；字段 Kotlin 驼峰 + `@SerialName("snake_case")`；Json 配置 `ignoreUnknownKeys = true`、`explicitNulls = false`；服务端枚举一律 `已知值 + Unknown(raw)`。端点编号沿用 04 第 2.2 节总表 `#1–#94`，新增端点从 `#95` 起顺序申请（在 `catalog/ENDPOINTS.md` 先登记占号再写代码）。

**端点状态**（`EndpointCatalog.status`）：

| 状态 | 含义 | 端上行为 |
|---|---|---|
| `EXISTING` | main 已有 | 正常调用 |
| `PENDING_BACKEND` | Flux 后端待新增（BE 包） | 方法存在，受功能开关；未就绪走降级 |
| `PENDING_ACCOUNT_SERVICE` | **待账号服务方案**（账号服务改动方案确认前） | 方法与 DTO 可以先按 04 写好并有假实现，**默认关闭**，不得在正式构建里打开 |

**按领域的来源登记**（2026-12-02 首版范围：云端不提供 Agent 和模型；账号服务只负责推送、账号级连接器、中转、任务排队，不调用模型；执行始终在电脑上）：

| 领域 | 来源 | 状态 | 备注 |
|---|---|---|---|
| 登录、换票、续期、OAuth 登录起点、`mail-status`、`register/send-code`、`register/token`、`password/forgot`、`password/reset`、`web-session`、设备列表 | 账号服务 | `EXISTING` | main `Account.kt` 已在用；登录页不出 GitHub |
| 改密码（#10）、注销 refresh token（#11） | 账号服务 | `PENDING_ACCOUNT_SERVICE` | 入口隐藏 |
| 对话、消息、SSE、停止、运行中切换、上传、文件下发（#13–#34 中已存在部分） | Flux 后端（经中转） | `EXISTING` | 电脑不在线时需要模型的写入改走排队（5.2.7） |
| 思考档位 | Flux 后端 | `EXISTING` | 复用 `/agent-runtime/thinking`、`/tasks/{id}/thinking-level` |
| 任务投影、重命名（BE-01）、幂等与恢复（BE-02）、执行目录（BE-03）、交互页面可编辑项（BE-07）、自定义连接器修改（BE-09） | Flux 后端 | `PENDING_BACKEND` | |
| 技能（#57）与技能管理 | Flux 后端 | `PENDING_BACKEND` | 管理接口需 BE 另立 |
| 模型密钥、订阅账号 | Flux 后端（电脑上） | `EXISTING` / `PENDING_BACKEND` | 不用平台模型密钥；账号服务不托管用户密钥 |
| 创作（文档/设计/交互页面）读写 | Flux 后端 | `EXISTING`（#35–#46 中已存在部分） | 电脑不在线时：已缓存的可预览，轻量编辑存本地草稿并进本地 `pending_operations` 待同步 |
| 素材整理（#47、#48） | Flux 后端执行；电脑不在线时经账号服务排队 | `PENDING_BACKEND` + 排队 `PENDING_ACCOUNT_SERVICE` | 需要模型 |
| 网页提取（#49）| 正文提取在本地 WebView；生成创作在 Flux 后端，离线时排队 | `PENDING_BACKEND` + 排队 `PENDING_ACCOUNT_SERVICE` | |
| 助理元数据（主助理、项目助理、关联对话） | **账号服务为唯一来源**；过渡期先调用 Flux 后端 | 账号服务 `PENDING_ACCOUNT_SERVICE`；过渡期 Flux 后端 `PENDING_BACKEND`（BE-05） | 与桌面「主助理」同一实体；切换来源只改 `EndpointCatalog` |
| 助理执行、子任务（#55、#56） | Flux 后端（电脑上） | `PENDING_BACKEND` | 执行始终在电脑上 |
| 电脑在线状态 | 账号服务 | `PENDING_ACCOUNT_SERVICE`（待账号服务方案） | 过渡：经中转探测 Flux 后端 `/health` |
| 任务排队（入队、列表、取消、状态） | 账号服务 | `PENDING_ACCOUNT_SERVICE`（待账号服务方案） | 5.2.7 |
| GitHub 授权（账号级托管、HTTPS 回调） | 账号服务 | `PENDING_ACCOUNT_SERVICE` | 属账号级连接器；App 只打开授权页、接收结果，不接触 code |
| 账号级连接器、公开 MCP 目录（#82–#84） | 账号服务 | `PENDING_ACCOUNT_SERVICE` | |
| 推送设备注册/注销与发送（#93、#94）、排队任务完成推送 | 账号服务 | `PENDING_ACCOUNT_SERVICE` | |
| 通知列表、未读数、偏好（#85–#90） | 账号服务（随推送） | `PENDING_ACCOUNT_SERVICE` | 待账号服务方案确认是否承接；本地提醒在端上，离线可用 |
| 提醒创建/取消（#91、#92） | 待定 | `PENDING_ACCOUNT_SERVICE` | 见问题清单 |
| 中转透传、`device=all` 聚合、设备凭据 | 账号服务 | `PENDING_ACCOUNT_SERVICE` | 端上 `{base}` 拼接逻辑不变 |
| 远程配置 `client_config` | 静态文件 `latest.json` | — | 不计接口；改它按发布流程审批 |
| `/api/v1/groups`、`/automations`、`/file-library`、`/desktop/*`、`/terminal`、`/billing/*`、`/memory` | — | **禁止** | App 不调用（扫描） |

### 5.5.3 数据库迁移编号（`:core:database`，FE-04）

- 一个账号一个库文件：`noBackupFilesDir/../databases/flux-{accountHash}.db`，SQLCipher（`net.zetetic:sqlcipher-android` + `SupportOpenHelperFactory`），口令 32 字节随机数、由 Keystore `flux.db.wrap.v1` 包裹。
- `FluxDatabase.version` 从 **1** 开始；`exportSchema = true`，schema JSON 入库 `core/database/schemas/`。
- **迁移编号串行申请**：要改表的包先在 `core/database/MIGRATIONS.md` 追加一行（版本号 N→N+1、拥有包、PR、表变更摘要）占号，FE-04 审过占号后才写代码；同一时刻只允许一个未合入的占号。
- 迁移类命名 `Migration_{N}_{N+1}`，文件 `migrations/Migration_{N}_{N+1}.kt`，每个都有 `MigrationTestHelper` 测试；草稿与待发送队列迁移后完整。
- 禁止 `fallbackToDestructiveMigration*`（扫描）。表名 `snake_case` 复数，列名 `snake_case`，实体类 `XxxEntity`，DAO `XxxDao`。
- 实体与 DAO 只在 `:core:database`；功能包要新表/新列，提需求给 FE-04 或发 PR 由 FE-04 审。

### 5.5.4 偏好键与旧数据迁移（`:core:datastore`，FE-04）

- 三个文件：`flux_app`（设备级）、`flux_session`、`flux_account_{hash}`（05 第 10 节）。键名 `领域.名称`，小写下划线，如 `theme.mode`、`paste.always_inline`、`assistant.last_assistant_id`；在 `PREFS.md` 登记（键、文件、类型、默认值、拥有包）。
- 0.9.x 覆盖安装迁移只做一次，记 `flux_app.migration_version`；之后再要迁移，编号 +1 并登记。

---

## 5.6 设计令牌（`:core:designsystem`，FE-01）

### 5.6.1 唯一来源与生成

- 视觉方向已定为「纸间」：暖纸色浅色、暖炭色深色、陶土红强调、宋体内容标题。**唯一来源**：`/workspace/flux-app-redesign/规范/设计令牌.json`。
- 仓库内放一份逐字副本：`core/designsystem/tokens/design-tokens.json`（含 1 处补充：`color.scrim`，见下）。设计改动先改设计侧 JSON，再同步副本；**禁止**直接改生成的 Kotlin。
- `build-logic` 任务 `generateFluxTokens` 从副本生成 `FluxColorTokens.kt`（浅、深两组常量）、`FluxTypeScale.kt`、`FluxSpacing.kt`、`FluxMotionTokens.kt`；单测 `TokensMatchJsonTest` 逐项比对 JSON 与运行时 `FluxColors` 实例，不等即失败（对应 07 FE-01「数值与令牌逐一相等」）。
- `:core:designsystem` 之外禁止出现颜色字面量（`Color(0x…)`、`Color.Red`、`#RRGGBB` 资源）——例外只有作者内容（设计画布节点颜色、交互页面）在 `:feature:create-design`/`:feature:create-page` 中按原色绘制，不随主题变化。扫描规则 BAN-COLOR-LITERAL。

### 5.6.2 颜色令牌命名与色值

JSON 键 `color.xxx` → Kotlin 属性：去掉 `color.`，复合词转小驼峰（`accentbg` → `accentBg`，`onaccent` → `onAccent`，`successbg` → `successBg`，`warnbg` → `warnBg`，`errorbg` → `errorBg`，`disabledink` → `disabledInk`）。

| 令牌 | Kotlin | 浅色 | 深色 | 用途 |
|---|---|---|---|---|
| `color.canvas` | `canvas` | `#F5F1EA` | `#24211F` | 画布 |
| `color.surface` | `surface` | `#FFFCF7` | `#2E2926` | 内容面 |
| `color.raised` | `raised` | `#FFFFFF` | `#39322D` | 浮层 |
| `color.subtle` | `subtle` | `#EBE5DC` | `#423A34` | 弱分区 |
| `color.line` | `line` | `#D7CFC4` | `#574B41` | 静态分隔 |
| `color.edge` | `edge` | `#8D8073` | `#A39181` | 交互边界 |
| `color.ink` | `ink` | `#302A26` | `#F5EDE4` | 主文字 |
| `color.secondary` | `secondary` | `#6D6258` | `#C4B6A7` | 次文字 |
| `color.muted` | `muted` | `#776A5F` | `#AD9C8A` | 注释文字 |
| `color.accent` | `accent` | `#AE4535` | `#F0A18A` | 陶朱强调 |
| `color.accentbg` | `accentBg` | `#F7E3D9` | `#52352C` | 强调底 |
| `color.onaccent` | `onAccent` | `#FFFFFF` | `#34231D` | 强调上文字 |
| `color.success` | `success` | `#455F6D` | `#BBCCD5` | 成功 / 信息 |
| `color.successbg` | `successBg` | `#E6EDF0` | `#303C43` | 成功底 |
| `color.warn` | `warn` | `#82582F` | `#E6BF94` | 警示 |
| `color.warnbg` | `warnBg` | `#F5E9DA` | `#4B3929` | 警示底 |
| `color.error` | `error` | `#AC3336` | `#FFA6A4` | 错误 |
| `color.errorbg` | `errorBg` | `#F9E2DF` | `#512F2E` | 错误底 |
| `color.disabled` | `disabled` | `#E8E1D8` | `#3B332D` | 禁用底 |
| `color.disabledink` | `disabledInk` | `#918579` | `#9D8B79` | 禁用文字 |
| `color.scrim`（补充） | `scrim` | `#000000` @ 12%（`0x1F000000`） | `#000000` @ 40%（`0x66000000`） | 浮层遮罩（01 第 3.1 节；DS-01 同步回设计令牌） |

各令牌「能用于 / 不能用于」以 01 第 3 节表格为准，FE-01 写进 KDoc。

### 5.6.3 深浅主题的组织

```kotlin
@Immutable data class FluxColors(val canvas: Color, /* …共 21 项，顺序同上表… */ val scrim: Color, val isDark: Boolean)
val LightFluxColors: FluxColors   // 生成
val DarkFluxColors: FluxColors    // 生成

enum class ThemeMode { SYSTEM, LIGHT, DARK }          // 持久化键 theme.mode（flux_app）

@Composable fun FluxTheme(mode: ThemeMode = ThemeMode.SYSTEM, content: @Composable () -> Unit)
object FluxTheme {
    val colors: FluxColors @Composable get() = LocalFluxColors.current
    val type: FluxTypography @Composable get() = LocalFluxTypography.current
    val shapes: FluxShapes …; val spacing: FluxSpacing …; val motion: FluxMotion …
}
```

- 浅、深两份实例结构完全相同，**只换实例不换结构**；任何新令牌必须同时给出浅、深两个值（生成任务缺一即失败）。
- `FluxTheme` 通过 `CompositionLocalProvider` 提供 `LocalFluxColors`、`LocalFluxTypography`、`LocalFluxShapes`、`LocalFluxSpacing`、`LocalFluxMotion`、`LocalReduceMotion`；切换主题不重建 Activity；状态栏/导航栏图标深浅随 `isDark`。
- Material3 `MaterialTheme` 只做兼容映射（`colorScheme` 由 `FluxColors` 派生，用于第三方/系统组件），**业务代码不得读取 `MaterialTheme.colorScheme`**（lint 规则）。
- 截图测试每页浅、深各一张（QA-04）；视觉基线以纸间令牌录制。

### 5.6.4 字体、间距、动效、图标令牌

- 字体族（对齐 JSON `字体`）：`FluxFonts.sans` = 系统中文无衬线（Noto Sans CJK SC，`FontFamily.Default`，不打包）；`FluxFonts.serif` = Noto Serif SC（思源宋体），用于内容标题、空态标题、文档 H1/H2。**打包 Noto Serif SC 子集**（已裁定）：字体文件放 `:core:designsystem` `res/font/`，子集按 GB2312 常用字 + 规格内全部固定文案生成，许可证（OFL）写入开源许可页；不用 Google 可下载字体，不依赖 GMS；子集外的字回退系统衬线字体。
- 字号阶梯 10/11/12/14/16/18/20/24/28/32 来自 JSON；样式令牌用 01 第 2.2 节的 23 个 `type.*`，Kotlin 名去掉 `type.` 后转小驼峰（`type.serif.display.l` → `serifDisplayL`，`type.body.read` → `bodyRead`，`type.micro.strong` → `microStrong`）。字重只用 400/700；10–11 sp 只用于辅助元信息。
- 间距：基数 4 dp，常用 4/8/12/16/20/24/32/48 → `FluxSpacing.s4…s48`；页边距 20 dp `pageMargin`；最小触控 48 dp；圆角 7/12/14/18/20 → `FluxShapes.r7…r20`。
- 动效：状态变化 120 ms、轻弹层 180 ms、页面过渡 220 ms；减少动态效果时直接切换。
- 图标：视觉尺寸 20/22/24 dp、线宽 1.7；`FluxIcons` 44 个 + `eyeOff`，不用 `material-icons-extended`。

---

## 5.7 构建、Manifest、签名与平台约束

1. **签名门禁**（`flux.android.application`）：
   - `release`（以及任何以后要分发的变体）只用官方 keystore：路径取 `FLUX_KEYSTORE_PATH`，构建机默认 `/home/box/.secrets/flux-dist/flux-a-release.jks`，口令/别名只从环境变量或 gitignored `signing.properties` 读取，**不入库、不打印**（日志只打印「已启用 / 未找到」和路径，不打印口令与别名之外的内容）。
   - 请求任何 release 任务时 keystore 不存在或口令缺失 → `GradleException` **构建失败**；不回落 AGP 默认 debug 签名、不换用其他 keystore（官方 jks 的别名叫什么不影响判断）。只跑 debug/测试时不触发此检查。
   - `debug` 变体只用 debug 签名，只用于本地与 CI，不对外分发。
   - **唯一签名源**：只用 `flux-a-release.jks`。@验收 已核对（2026-12-02）：其证书 SHA-256 以 `ec560d8d7ae3` 开头，与现网 0.9.20 / vc1005 同一把证书；证书 DN 为 `CN=Android Debug` 只是名字，实际就是 release key。**禁止**使用同目录的 `flux-a-debug.keystore`、`~/.android/debug.keystore` 或 AGP 默认 debug 签名来签任何要分发的包；签名门禁按路径/环境变量取 jks，不按 DN 或别名判断「是不是 debug」。
   - CI：release 产物用 `apksigner verify --print-certs` 读取证书 SHA-256，与前缀 `ec560d8d7ae3` 比对（前缀常量写在 `build-logic`，公钥指纹不是秘密），不符即失败。任何脚本、文档、CI 日志都不得读取 keystore 内容或打印口令。交付物是 **APK**（不是 AAB）。
2. **Manifest**（`:app`，FE-00）：权限只声明 `INTERNET`、`ACCESS_NETWORK_STATE`、`RECORD_AUDIO`、`CAMERA`、`POST_NOTIFICATIONS`、`RECEIVE_BOOT_COMPLETED`、`VIBRATE`、`REQUEST_INSTALL_PACKAGES`（应用内更新）、FCM 自带项；**不声明任何位置权限**，对依赖传入的 `ACCESS_FINE_LOCATION`/`ACCESS_COARSE_LOCATION` 用 `tools:node="remove"`，CI 检查合并后 Manifest。`allowBackup=false`、`data_extraction_rules.xml`、`backup_rules.xml`、`usesCleartextTraffic=false`，删除 IP 明文例外。深链与分享入口按 07 FE-00 第 5 项。
3. **推送与兜底**（`:core:push`，FE-19）：FCM 为主通道；启动时用 `GoogleApiAvailability` 判断，无 GMS 或令牌获取失败时自动进入兜底：本地备份提醒（`setAndAllowWhileIdle`，开机重调度）、App 前台时拉未读数、WorkManager 唯一周期任务 `unread-poll`（系统下限 15 分钟）。推送与本地提醒按 `item_id` 去重。推送设备注册（#93/#94）属账号服务待确认，未就绪时只走兜底。
4. **语音**（`:feature:voice`，FE-09）：whisper.cpp 通过 JNI 打进 APK，模型用 **`ggml-base-q5_1`**（已裁定，约 57 MB），放 `src/main/assets/whisper/`（`noCompress`），首次使用不下载、音频不出设备；许可证写入开源许可页。**release 只出 `arm64-v8a`**（`ndk.abiFilters`），**APK 不超过 150 MB**，FE-20 在 CI 里检查 release APK 体积，超限即失败（这是体积硬上限，不属于「只跟踪」的性能阈值）。系统端侧识别（Android 12+）可作为加速路径。
5. **本地库**：只用 SQLCipher 加密的 Room（5.5.3）；禁止未加密的 SQLite、禁止把消息原文写入 SharedPreferences/日志。
6. **R8 与性能**：release 开 R8；Baseline Profile 由 FE-20 生成；`StrictMode` 只在 debug。

---

## 5.8 字符串与用词

- 只提供 `res/values/strings.xml`（简体中文），不建 `values-en` 等；每个模块自带字符串，`resourcePrefix` 强制：`:feature:chat-thread` → `chat_thread_`，`:core:designsystem` → `ds_` 等，避免合并冲突。
- 用户可见词：一律「创作」（不出现「作品」「Artifact」）；「主助理」「项目助理」（不出现「项目管家」）；不出现「群聊」「群组」。
- 底部导航三个词只在 `:core:navigation` 定义一次。

---

## 5.9 扫描与检查（CI，FE-00 接入；规则由 SR-03 补全）

| 规则 | 检查内容 |
|---|---|
| BAN-GROUP | 源码与字符串中出现 `/groups`、`group_id`、「群聊」「群组」 |
| BAN-WORDS | 用户可见字符串出现「作品」「项目管家」、英文界面词 |
| BAN-GITHUB-LOGIN | `:feature:auth` 中出现 `oauth/github` 或 GitHub 按钮 |
| BAN-SECURE-INPUT | 任何对 `secure_input` 提供输入控件或提交接口 |
| BAN-APPROVAL-M1 | M3 审批包立项前出现 `decision` 批准/拒绝调用 |
| BAN-LOCATION | 合并后 Manifest 含位置权限 |
| BAN-CLEARTEXT | 网络安全配置有明文例外 |
| BAN-DEBUG-SIGN | release 签名配置回落 `signingConfigs.debug`、引用 `flux-a-debug.keystore` 或 `~/.android/debug.keystore`（官方 jks 的 DN/别名带 Debug 字样不算违规，以路径和指纹为准） |
| BAN-COLOR-LITERAL | `:core:designsystem` 之外的颜色字面量（作者内容白名单除外） |
| BAN-DESTRUCTIVE-MIGRATION | `fallbackToDestructiveMigration` |
| BAN-REPLAY | 非「发送消息」端点声明 `ONCE_AFTER_REFRESH`；发送消息端点缺 `client_message_id` |
| BAN-FIVE-AGENTS | 写死执行 Agent 列表或隐藏 DSH |
| BAN-HOSTED-KEY | 账号服务 DTO/请求中出现密钥明文字段（`api_key`、`secret`、`token` 值上传）；出现平台模型密钥常量 |
| BAN-CLOUD-MODEL | 端上调用账号服务的任何模型/对话执行接口（账号服务不调用模型） |
| OFFLINE-GATE | `NEEDS_COMPUTER` 入口在电脑不在线时禁用而非排队，或自造提示文案 |
| MODULE-GRAPH | 5.1.3/5.1.4 依赖白名单、功能模块互相依赖 |
| ROUTE-OWNER | 路由未登记或一个路由多个拥有者 |
| 06 第 19.1 节 | 规格扫描清单全部规则 |

---

## 5.10 测试约定

- 单元测试放各模块 `src/test`；Compose UI 断言沿用现有 JVM/Robolectric 方案（本机无模拟器）。
- 接口样例（QA-01）放 `:core:testing` `fixtures/api/<来源>/<编号>-<名称>.json`，来源目录分 `flux-backend/`、`account-service/`；账号服务待确认的端点样例放 `account-service/pending/`。
- 截图测试：每页浅、深各一张，字体 1.0 与 2.0（QA-04 框架）。
- **画布对照测试**（`:feature:create-design`，FE-12）：以设计工作室 `#44` 的预览 HTML 为渲染基准。夹具对 `fixtures/design-parity/<designId>/{spec.json, preview.html, preview.png}` 由 QA-01 从设计工作室导出；测试把原生渲染结果与 `preview.png` 做像素对比，容差与掩码在夹具里声明；不一致时以预览 HTML 为准修渲染器。
- **性能**（`:benchmark`，FE-20/QA-06）：冷启动、`chat/home` 滚动、消息滚动、流式、画布手势；CI 作业 `continue-on-error: true`，阈值只记录趋势、不阻断合并和发布。
- 每个工作包一个 PR；双审查、CI、验收；SR 包补齐前只能记为「已开发自测」，不能记为「完成」。

---

## 5.11 裁定记录与待拍板

### 已裁定（2026-12-02，@产品）

| 事项 | 裁定 | 落点 |
|---|---|---|
| 依赖注入 | Hilt（KSP） | 5.1.1 |
| 宋体 | 打包 Noto Serif SC 子集，不用 Google 可下载字体 | 5.6.4 |
| 语音模型 | Whisper `base q5_1`；release 只出 `arm64-v8a`；APK ≤ 150 MB | 5.7 第 4 项 |
| 技能管理 | 编号 FE-21，`:feature:skills`，路由 `me/skills*` | 5.1.2、5.5.1 |
| 粘贴与语音偏好 | 新页面 `me/input`「输入与语音」 | 5.5.1 |
| 版本口径 | 以 main 的 0.9.20 / versionCode 1005 为准，重做期间不改 | 5.4.1 |
| 包归属执行 | `owner-ok:<包号>` 标签 + CI 检查 + SR-03 审查 | 5.3.3 |
| 签名 | 只用 `flux-a-release.jks`，指纹前缀 `ec560d8d7ae3`（@验收 已核对） | 5.7 第 1 项 |
| 令牌文件 | 以 `规范/设计令牌.json` 为准 | 5.6.1 |
| 注册/找回 | 沿用验证码流程，`auth/verify-email`、`auth/reset` 按 5.5.1 调整，删邮件链接深链 | 5.5.1 |

### 仍待拍板

1. **账号服务方案**：电脑在线状态、排队任务（入队、列表、取消、完成推送）、助理元数据的接口与切换时间；通知列表/未读数和提醒创建（#85–#92）由谁承接；任务已被电脑取走后手机取消的处理（暂定提示去对话里停止）。在此之前端上按 5.2.7 过渡实现，助理元数据先调 Flux 后端。
2. **不需要模型的写操作**（如创作轻量编辑保存、通知已读）暂定只留本地 `pending_operations`，电脑上线后执行，不进账号服务队列——请确认。
3. **CI 的 `FLUX_KEYSTORE_BASE64`** 是否就是 `flux-a-release.jks`：由产品/验收确认，开发不读取。
