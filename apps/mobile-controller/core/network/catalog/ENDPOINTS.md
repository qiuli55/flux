# FE-03 端点登记表

本表由 `EndpointCatalog.kt` 维护，`EndpointCatalogTest` 会校验两者一致。

规则（`docs/ENGINEERING.md` 5.5.2）：

- 编号沿用 `04_接口规范.md` 第 2.2 节总表；04 未单列但 main 已在用的端点从 #95 起占号。
- `ReplayPolicy` 只能在登记表声明：GET 为 `GET_ONCE`；发送消息为 `ONCE_AFTER_REFRESH`；其余写请求为 `NONE`。
- `PENDING_ACCOUNT_SERVICE` 的路径是占位，待账号服务方案；默认关闭，不得在正式构建里打开。
- `FORBIDDEN` 路径只用于扫描与测试，App 不得调用。

| 编号 | 方法 | 路径 | 来源 | 状态 | 重放 | 功能开关 |
|---:|---|---|---|---|---|---|
| 1 | POST | /api/auth/login/token | ACCOUNT_SERVICE | EXISTING | NONE | — |
| 2 | POST | /api/auth/exchange | ACCOUNT_SERVICE | EXISTING | NONE | — |
| 3 | POST | /api/auth/token | ACCOUNT_SERVICE | EXISTING | NONE | — |
| 4 | GET | /api/devices | ACCOUNT_SERVICE | EXISTING | GET_ONCE | — |
| 8 | POST | /api/auth/password/forgot | ACCOUNT_SERVICE | EXISTING | NONE | — |
| 9 | POST | /api/auth/password/reset | ACCOUNT_SERVICE | EXISTING | NONE | — |
| 95 | GET | /api/auth/mail-status | ACCOUNT_SERVICE | EXISTING | GET_ONCE | — |
| 96 | POST | /api/auth/register/send-code | ACCOUNT_SERVICE | EXISTING | NONE | — |
| 97 | POST | /api/auth/register/token | ACCOUNT_SERVICE | EXISTING | NONE | — |
| 98 | POST | /api/auth/web-session | ACCOUNT_SERVICE | EXISTING | NONE | — |
| 99 | GET | /api/auth/oauth/{provider}/start | ACCOUNT_SERVICE | EXISTING | GET_ONCE | — |
| 12 | GET | /api/v1/health | FLUX_BACKEND | EXISTING | GET_ONCE | — |
| 13 | GET | /api/v1/agents | FLUX_BACKEND | EXISTING | GET_ONCE | — |
| 15 | GET | /api/v1/tasks | FLUX_BACKEND | EXISTING | GET_ONCE | — |
| 16 | POST | /api/v1/tasks | FLUX_BACKEND | EXISTING | ONCE_AFTER_REFRESH | — |
| 17 | GET | /api/v1/tasks/{task_id} | FLUX_BACKEND | EXISTING | GET_ONCE | — |
| 19 | GET | /api/v1/tasks/{task_id}/messages | FLUX_BACKEND | EXISTING | GET_ONCE | — |
| 20 | POST | /api/v1/tasks/{task_id}/messages | FLUX_BACKEND | EXISTING | ONCE_AFTER_REFRESH | — |
| 21 | POST | /api/v1/tasks/{task_id}/continue | FLUX_BACKEND | EXISTING | ONCE_AFTER_REFRESH | — |
| 22 | POST | /api/v1/tasks/{task_id}/start | FLUX_BACKEND | EXISTING | NONE | — |
| 23 | POST | /api/v1/tasks/{task_id}/cancel | FLUX_BACKEND | EXISTING | NONE | — |
| 27 | GET | /api/v1/tasks/{task_id}/stream | FLUX_BACKEND | EXISTING | GET_ONCE | — |
| 28 | GET | /api/v1/tasks/{task_id}/events | FLUX_BACKEND | EXISTING | GET_ONCE | — |
| 32 | POST | /api/v1/uploads | FLUX_BACKEND | EXISTING | NONE | — |
| 100 | GET | /api/v1/agent-runtime/thinking | FLUX_BACKEND | EXISTING | GET_ONCE | — |
| 101 | POST | /api/v1/tasks/{task_id}/thinking-level | FLUX_BACKEND | EXISTING | NONE | — |
| 102 | GET | /api/presence | ACCOUNT_SERVICE | PENDING_ACCOUNT_SERVICE | GET_ONCE | features.computer_presence |
| 103 | GET | /api/queue | ACCOUNT_SERVICE | PENDING_ACCOUNT_SERVICE | GET_ONCE | features.queued_tasks |
| 104 | POST | /api/queue | ACCOUNT_SERVICE | PENDING_ACCOUNT_SERVICE | NONE | features.queued_tasks |
| 105 | POST | /api/queue/{queue_id}/cancel | ACCOUNT_SERVICE | PENDING_ACCOUNT_SERVICE | NONE | features.queued_tasks |
| 9001 | GET | /api/v1/groups | FLUX_BACKEND | FORBIDDEN | NONE | — |
| 9002 | GET | /api/v1/automations | FLUX_BACKEND | FORBIDDEN | NONE | — |
| 9003 | GET | /api/v1/file-library | FLUX_BACKEND | FORBIDDEN | NONE | — |
| 9004 | GET | /api/v1/desktop/{path} | FLUX_BACKEND | FORBIDDEN | NONE | — |
| 9005 | GET | /api/v1/terminal | FLUX_BACKEND | FORBIDDEN | NONE | — |
| 9006 | GET | /api/v1/billing/{path} | FLUX_BACKEND | FORBIDDEN | NONE | — |
| 9007 | GET | /api/v1/memory | FLUX_BACKEND | FORBIDDEN | NONE | — |

## 占位说明

`/api/presence`、`/api/queue`、`/api/queue/{queue_id}/cancel` 均为占位路径，待账号服务方案（`04` 第 5.2.7 节）。
在接口就绪前，`ComputerPresenceRepository` 用 `RELAY_PROBE` 过渡，`QueuedTaskRepository` 只使用本地 `pending_operations`。
