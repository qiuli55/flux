# 路由表（FE-02）

> 唯一来源：`:core:navigation` 的 `FluxRoutes.kt`。新增或调整路由必须先改代码，再同步本表
> （docs/ENGINEERING.md 5.5.1）；`RoutesDocTest` 会逐条比对，文档与代码不一致时单测失败。
>
> 参数规则见 00 第 4.3、4.4 节：路径段参数必填，查询串参数可选；
> 参数不合法时按「内容不存在或已被删除」处理，不发请求。
>
> 已按裁定删除：`https://flux.qiuli55.top/app/reset`、`https://flux.qiuli55.top/app/verify`
> 两条邮件链接深链；`auth/verify-email` 为验证码步骤，`auth/reset` 只接受邮箱 + 验证码。

## chat（8 条）

| 路由 | 拥有模块 | 来源 | 需要登录 | 底栏 | 参数 |
|---|---|---|---|---|---|
| `chat/home` | `:feature:chat-home` | 00 §4.2 | 是 | 是 | 无 |
| `chat/thread/new` | `:feature:chat-thread` | 00 §4.3 | 是 | 否 | agentId: UUID（可选） |
| `chat/thread/{taskId}` | `:feature:chat-thread` | 00 §4.3 | 是 | 否 | taskId: UUID |
| `assistant/main` | `:feature:assistant` | 00 §4.3 | 是 | 否 | 无 |
| `assistant/project/{paId}` | `:feature:assistant` | 00 §4.3 | 是 | 否 | paId: 不透明 ID |
| `assistant/project/{paId}/history/{taskId}` | `:feature:assistant` | 00 §4.3 | 是 | 否 | paId: 不透明 ID；taskId: UUID |
| `assistant/project/new` | `:feature:assistant` | 00 §4.3 | 是 | 否 | 无 |
| `assistant/project/new/confirm` | `:feature:assistant` | 00 §4.3 | 是 | 否 | 无 |

## create（10 条）

| 路由 | 拥有模块 | 来源 | 需要登录 | 底栏 | 参数 |
|---|---|---|---|---|---|
| `create/home` | `:feature:create` | 00 §4.2 | 是 | 是 | filter: 筛选值（可选） |
| `create/doc/{artifactId}` | `:feature:create` | 00 §4.3 | 是 | 否 | artifactId: UUID |
| `create/doc/{artifactId}/edit` | `:feature:create` | 00 §4.3 | 是 | 否 | artifactId: UUID |
| `create/design/{designId}` | `:feature:create-design` | 00 §4.3 | 是 | 否 | designId: 设计稿 ID |
| `create/design/{designId}/edit` | `:feature:create-design` | 00 §4.3 | 是 | 否 | designId: 设计稿 ID |
| `create/page/{artifactId}` | `:feature:create-page` | 00 §4.3 | 是 | 否 | artifactId: UUID |
| `create/page/{artifactId}/edit` | `:feature:create-page` | 00 §4.3 | 是 | 否 | artifactId: UUID |
| `organize/receive` | `:feature:organize` | 00 §4.3 | 是 | 否 | 无 |
| `organize/generate` | `:feature:organize` | 00 §4.3 | 是 | 否 | 无 |
| `organize/progress/{jobId}` | `:feature:organize` | 00 §4.3 | 是 | 否 | jobId: 不透明 ID |

## browser（3 条）

| 路由 | 拥有模块 | 来源 | 需要登录 | 底栏 | 参数 |
|---|---|---|---|---|---|
| `browser` | `:feature:browser` | 00 §4.3、§7.2（url 只接受 http/https） | 否 | 否 | url: http/https 网址（可选）；origin: 非空文本（可选） |
| `browser/extract` | `:feature:browser` | 00 §4.3 | 是 | 否 | 无 |
| `browser/extract/result` | `:feature:browser` | 00 §4.3 | 是 | 否 | artifactId: UUID（可选） |

## me（25 条）

| 路由 | 拥有模块 | 来源 | 需要登录 | 底栏 | 参数 |
|---|---|---|---|---|---|
| `me/home` | `:feature:me` | 00 §4.2 | 否 | 是 | 无 |
| `me/subscriptions` | `:feature:me` | 00 §4.3 | 是 | 否 | 无 |
| `me/subscriptions/{provider}` | `:feature:me` | 00 §4.3 | 是 | 否 | provider: 订阅服务方 |
| `me/subscriptions/gemini` | `:feature:me` | 00 §4.3 | 是 | 否 | 无 |
| `me/connectors` | `:feature:connectors` | 00 §4.3 | 是 | 否 | 无 |
| `me/connectors/github` | `:feature:connectors` | 00 §4.3 | 是 | 否 | 无 |
| `me/connectors/github/waiting` | `:feature:connectors` | 00 §4.3、§7.1（state 只存在内存） | 是 | 否 | state: 非空文本（可选） |
| `me/connectors/github/result` | `:feature:connectors` | 00 §4.3 | 是 | 否 | outcome: 授权结果（可选）；reason: 非空文本（可选） |
| `me/connectors/directory` | `:feature:connectors` | 00 §4.3 | 是 | 否 | 无 |
| `me/connectors/{connectorId}` | `:feature:connectors` | 00 §4.3 | 是 | 否 | connectorId: 连接器 ID |
| `me/connectors/custom/edit` | `:feature:connectors` | 00 §4.3 | 是 | 否 | connectorId: 连接器 ID（可选） |
| `me/keys` | `:feature:keys` | 00 §4.3 | 是 | 否 | 无 |
| `me/keys/new` | `:feature:keys` | 00 §4.3 | 是 | 否 | provider: 密钥服务方（可选） |
| `me/keys/{keyId}` | `:feature:keys` | 00 §4.3 | 是 | 否 | keyId: UUID |
| `me/keys/{keyId}/remove` | `:feature:keys` | 00 §4.3 | 是 | 否 | keyId: UUID |
| `me/notifications` | `:feature:notifications` | 00 §4.3 | 是 | 否 | 无 |
| `me/notifications/{itemId}` | `:feature:notifications` | 00 §4.3 | 是 | 否 | itemId: 不透明 ID |
| `me/notifications/settings` | `:feature:notifications` | 00 §4.3 | 否 | 否 | 无 |
| `me/appearance` | `:feature:me` | 00 §4.3 | 否 | 否 | 无 |
| `me/security` | `:feature:auth` | 00 §4.3；ENGINEERING §5.1.2（账号安全归 :feature:auth） | 是 | 否 | 无 |
| `me/security/password` | `:feature:auth` | 00 §4.3；ENGINEERING §5.5.1（入口受开关隐藏） | 是 | 否 | 无 |
| `me/security/logout` | `:feature:auth` | 00 §4.3 | 是 | 否 | 无 |
| `me/skills` | `:feature:skills` | ENGINEERING §5.5.1（C8 裁定，FE-21） | 是 | 否 | 无 |
| `me/skills/{skillId}` | `:feature:skills` | ENGINEERING §5.5.1（C8 裁定，FE-21） | 是 | 否 | skillId: 不透明 ID |
| `me/input` | `:feature:me` | ENGINEERING §5.5.1（「输入与语音」裁定） | 是 | 否 | 无 |

## auth（5 条）

| 路由 | 拥有模块 | 来源 | 需要登录 | 底栏 | 参数 |
|---|---|---|---|---|---|
| `auth/login` | `:feature:auth` | 00 §4.3；ENGINEERING §5.5.1（next 只接受内部路由） | 否 | 否 | next: 内部路由名（可选） |
| `auth/register` | `:feature:auth` | 00 §4.3 | 否 | 否 | 无 |
| `auth/verify-email` | `:feature:auth` | 00 §4.3；ENGINEERING §5.5.1（验证码步骤） | 否 | 否 | email: 邮箱（可选） |
| `auth/forgot` | `:feature:auth` | 00 §4.3 | 否 | 否 | email: 邮箱（可选） |
| `auth/reset` | `:feature:auth` | 00 §4.3；ENGINEERING §5.5.1（邮箱 + 验证码，不接受 token） | 否 | 否 | email: 邮箱；code: 验证码 |

## 合计

| Tab | 路由数 |
|---|---|
| chat | 8 |
| create | 10 |
| browser | 3 |
| me | 25 |
| auth | 5 |
| **合计** | **51** |
