# API 样例夹具

来源：`/workspace/flux-app-redesign/规格/04_接口规范.md` 各节示例。

| 文件 | 规格来源 | 说明 |
|---|---|---|
| `flux-backend/send-message-response.json` | 04 第 6.5 节 | 发送消息响应，含 task 与 messages |
| `flux-backend/messages-list.json` | 04 第 6.6 节 | 消息列表，含 `metadata.count` / `has_more` |
| `flux-backend/task-event.json` | 04 第 6.10 节 | SSE 事件 data |
| `account-service/login-token.json` | 04 第 3.1 节 | 邮箱登录响应（非信封） |
| `account-service/devices.json` | 04 第 3.4 节 | 设备列表（非信封数组） |
| `account-service/token-refresh.json` | 04 第 3.3 节 | 续期响应，结构同 3.1 |

约束：

- 只用于解码测试，不包含任何真实账号、令牌或密钥；
- 字段以规格为准，规格更新时同步修改并说明来源；
- 不新增与规格无关的字段，避免测试掩盖契约差异。
