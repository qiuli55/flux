# Flux 客户端接口待对齐

1. 主文档未定义已验证 Bot 私聊对象的查询。`GET /bot-links/targets` 是客户端当前的最小查询请求，需服务端冻结路径及 `id, alias, verified` 字段。查询失败时界面不显示已连接对象。
2. `POST /bot-links` 当前按文档发送 `task_id, target_id, fields, expires_in, client_request_id`。请冻结目标标识、字段白名单枚举与邀请读回字段。
3. `POST /bot-links/resolve` 的响应目前按最小只读字段 `task_id, title, status, source_revision, checks, summary` 解析。需要冻结只读预览与实际 `Task` 的兼容关系。
4. `remind_later` 的路径、时间、幂等键及读回尚未定义，客户端不会推测请求。
