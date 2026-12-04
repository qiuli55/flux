# 手机端（apps/mobile-controller）包 → 模块归属

> 内容取自 `docs/ENGINEERING.md` 5.1.2。改动某模块前先确认拥有包；跨包改动需拥有包负责人审。
> GitHub 层面的负责人映射见 `.github/CODEOWNERS`（本次 FE-00 不改仓库根目录，后续接入）。

| 模块 | 职责 | 拥有包 | 类型 |
|---|---|---|---|
| `:app` | `Application`、`MainActivity`、导航宿主装配、DI 根、Manifest、`res/xml` | FE-00 | application |
| `build-logic` | 约定插件、签名门禁、模块图检查、令牌代码生成任务 | FE-00 | included build |
| `:core:common` | 纯 Kotlin：`Outcome`/错误基类、协程调度器、`Clock`、ID 生成、日志接口 | FE-00 | jvm |
| `:core:platform` | Android 工具：`FLAG_SECURE`、`StrictMode`/LeakCanary 调试接入、权限请求封装、触感常量 | FE-00 | library |
| `:core:model` | 领域模型（`Known<T>`、账号设备、执行设置、对话、消息、附件、助理、创作、连接器、技能、通知） | FE-04 | jvm |
| `:core:designsystem` | 颜色/字体/形状/间距/动效/图标令牌、`FluxTheme`、基础组件、组件展示页 | FE-01 | library+compose |
| `:core:navigation` | 路由表、参数校验、`FeatureEntry`、导航宿主 API、返回栈、深链、分享入口转交 | FE-02 | library+compose |
| `:core:network` | 两个 OkHttp 客户端、信封解码、错误模型、鉴权与重放、SSE、上传下载、DTO/API、端点登记、脱敏日志 | FE-03 | library |
| `:core:database` | Room + SQLCipher：`FluxDatabase`、实体与 DAO、迁移与版本号、schema JSON | FE-04 | library |
| `:core:datastore` | DataStore 实例、偏好键登记表、0.9.x 旧数据迁移 | FE-04 | library |
| `:core:security` | Keystore、`TokenStore`、数据库口令、PKCE | FE-04（SR-01 共同审） | library |
| `:core:config` | 远程配置读取/缓存/默认值、`FeatureFlags`、调试设置 | FE-04 | library |
| `:core:data` | 仓库接口与实现、读写合并、待发送队列、DTO→领域映射、账号切换与退出清除 | FE-04 框架（领域子包见 5.3.2） | library |
| `:core:testing` | 测试夹具：MockWebServer 样例、假仓库、测试 DI 模块、设计对照夹具 | QA-01 | library（仅 testImplementation） |
| `:benchmark` | Macrobenchmark 与 Baseline Profile | FE-20 | test |
| `:feature:*` | 各功能页；本次 FE-00 不建模块，白名单与归属见 5.1.2 / 5.1.4 | FE-05 起 | feature |

## 后续模块（本次未创建）

| 模块 | 拥有包 |
|---|---|
| `:core:conversation` | FE-07 |
| `:core:editing` | FE-11 |
| `:core:push` | FE-19 |
| `:core:update` | FE-20 |
| `:core:screenshot-testing` | QA-04 |
| `:feature:auth` | FE-05 |
| `:feature:chat-home` | FE-06 |
| `:feature:chat-thread` | FE-07 |
| `:feature:composer-api`、`:feature:composer` | FE-08 |
| `:feature:voice` | FE-09 |
| `:feature:assistant` | FE-10 |
| `:feature:create`、`:feature:create-design`、`:feature:create-page` | FE-11 / FE-12 / FE-13 |
| `:feature:organize` | FE-14 |
| `:feature:browser` | FE-15 |
| `:feature:me`、`:feature:connectors`、`:feature:keys`、`:feature:skills` | FE-16 / FE-17 / FE-18 / FE-21 |
| `:feature:notifications` | FE-19 |
| `:legacy` | FE-00（只删不加，M1 结束删除） |
