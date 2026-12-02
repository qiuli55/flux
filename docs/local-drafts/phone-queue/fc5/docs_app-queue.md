# 电脑离线任务队列（`app-queue`）

方案第三版第 5 节的实现说明。手机在没有「在线且接受排队」的电脑时，把需要
模型的整理 / 创作任务和素材暂存到账号服务；电脑上线后用设备令牌领取、下载
素材、执行并回传结果。账号服务**不解析、不执行**任务内容，只负责状态流转、
配额与加密存储。

- 代码：`app/mobile/packages/queue/`
- 迁移：1009 `app_queue_tasks`、1010 `app_queue_blobs` + `app_queue_task_blobs`、
  1011 `app_queue_task_events`
- 测试：`tests/test_app_queue.py`
- 后台循环名：`queue-cleanup`，每 60 秒一轮

## 1. 表结构

| 表 | 说明 |
|---|---|
| `app_queue_tasks` | 一条排队任务；`task_id` 是 UUID 对外 id，`(user_id, client_operation_id)` 唯一用于幂等 |
| `app_queue_blobs` | 一份素材的元数据；文件本身加密落盘 |
| `app_queue_task_blobs` | 任务与素材的关联，`ord` 保留上传顺序 |
| `app_queue_task_events` | 状态变化历史，`actor` 为 `app` / `device:{id}` / `system` |

任务字段（节选）：`kind`、`title`、`params_json`、`target_device_id`、`status`、
`attempt`、`max_attempts`（默认 3）、`lease_device_id`、`lease_token_hash`、
`lease_expires_at`、`cancel_requested_at`、`stage`、`progress`、`result_json`、
`error_code`、`error_message`、`bytes_total`、`created_at`、`updated_at`、
`claimed_at`、`started_at`、`finished_at`、`expires_at`、`purge_after`。

索引：`(status, created_at)`、`(user_id, status)`、`lease_expires_at`、`expires_at`。

迁移由底座 `app.mobile.core.schema.ensure_app_schema()` 统一收集执行：本包的
`MIGRATIONS` 是普通列表，底座启动时按编号升序应用；测试或工具在任意引擎上
直接调用 `ensure_app_schema(engine)` 即可。

## 2. 接口清单

全部在 `/api/app/*`，统一五段式信封 `{success, code, message, data, metadata}`；
唯一例外是素材下载，直接返回二进制流（错误仍按信封返回）。

### 2.1 手机端（用户 access token）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/app/queue/blobs` | multipart 上传一份素材，字段名 `file`；返回 `blob_id`、`file_name`、`mime`、`size_bytes`、`sha256`、`expires_at` |
| DELETE | `/api/app/queue/blobs/{blob_id}` | 删除未被任务引用的素材；被引用返回 409 `blob_in_use` |
| POST | `/api/app/queue/tasks` | 建任务，见 2.3 |
| GET | `/api/app/queue/tasks` | 列表：`status`（可逗号分隔多个）、`limit`（1–100，默认 20）、`page_token`；`metadata.next_page_token` 为下一页游标 |
| GET | `/api/app/queue/tasks/{task_id}` | 详情：状态、阶段、进度、结果、错误、`expires_at`、素材与事件时间线 |
| POST | `/api/app/queue/tasks/{task_id}/cancel` | 幂等；终态直接返回当前状态 |
| POST | `/api/app/queue/tasks/{task_id}/retry` | 仅 `failed` 且满足 5.3 第 8 条 |
| GET | `/api/app/queue/usage` | `{used_bytes, limit_bytes, earliest_expiry_at, queued_count}` |

### 2.2 电脑端（设备令牌）

请求头：`Authorization: Bearer <device_token>`，路径里的 `device_id` 必须与
令牌匹配；租约相关接口另带 `X-Flux-Lease: <lease_token>`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/app/device/{device_id}/queue/pending` | `{count, oldest_created_at}`，只算本账号、本设备可领的 queued 任务 |
| POST | `/api/app/device/{device_id}/queue/claim` | `{kinds:[...], max:1}`；返回 `task`、`lease_token`（明文只给一次）、`lease_expires_at`、`blobs`；没有任务时 `task=null` |
| GET | `/api/app/device/{device_id}/queue/tasks/{task_id}/blobs/{blob_id}` | 流式解密下载素材，返回明文，校验 sha256 |
| POST | `.../queue/tasks/{task_id}/start` | `claimed → running` |
| POST | `.../queue/tasks/{task_id}/heartbeat` | `{stage, progress}`，续租；返回 `{task, lease_expires_at, cancel_requested}` |
| POST | `.../queue/tasks/{task_id}/complete` | `{result:{artifact_id,title,route}}`；按 `task_id` 幂等 |
| POST | `.../queue/tasks/{task_id}/fail` | `{error_code, error_message, retryable}` |
| POST | `.../queue/tasks/{task_id}/release` | 主动交还，`attempt` 回退 1 |
| POST | `.../queue/tasks/{task_id}/cancel-ack` | 确认已停止，`{note?}`；转 `cancelled` |

`claim` 的 `kinds` 为空表示支持全部白名单类型；`max` 首版只支持 1。
`pending` / `claim` 都会刷新 `app_device_profiles.last_queue_poll_at`，没有档案
时自动建一行（`accepts_queue` 保持默认 `false`）。

### 2.3 建任务

```json
{
  "client_operation_id": "uuid-or-opaque",
  "kind": "organize",
  "title": "整理这次分享",
  "params": {"source": "share"},
  "blob_ids": ["..."],
  "target_device_id": null
}
```

- `kind` 白名单：`organize`、`create_doc`、`create_page`、`create_design`；
  其他类型 422 `unsupported_kind`（`extract` 和普通对话不入队）。
- `client_operation_id` 也可以只放在 `Idempotency-Key` 头里；两者都给时必须
  一致，否则 409 `idempotency_conflict`。
- 同一 `(user_id, client_operation_id)` 首次创建返回 200；同参数重复提交返回
  同一任务、也是 200；参数不同返回 409 `idempotency_conflict`。
- `title` ≤ 120 字；`params` 序列化后 ≤ 16 KiB；`title` / `params` 命中
  `app/routers/memory.py` 的密钥红线（`_SECRET_PATTERNS`）时返回 400
  `secret_detected`。
- `blob_ids` 最多 5 份，必须属于本人、未删除、未过期；别人的素材 404，过期或
  已删除 410 `attachment_expired`。
- `target_device_id` 若给出，必须是该账号未注销的设备，否则 404。
- 任务 `expires_at` = 创建时间 + `FLUX_CLOUD_APP_QUEUE_TTL_HOURS`。

## 3. 状态机

```
创建 → queued
queued  --claim--> claimed --start--> running --complete--> succeeded
queued  --cancel--> cancelled
queued/claimed --到期/租约到期---> expired（claimed 到期）
claimed/running --租约超时且次数未用完且未过期--> queued
claimed/running --租约超时，其余情况--> failed (lease_lost)
claimed/running --cancel_requested + 心跳--> cancel-ack --> cancelled
claimed/running --租约超时且已请求取消--> cancelled
failed --用户 retry--> queued
```

规则：

1. 所有转换都用带状态（设备侧还带租约哈希、设备、有效期）条件的 UPDATE，
   行数为 0 即视为状态已变化；非法转换返回 409 `invalid_state_transition`。
2. 租约时长 `FLUX_CLOUD_APP_QUEUE_LEASE_SEC`（默认 120 秒）；领取后未 `start`
   也按租约超时。
3. 租约超时由清理循环处理：已请求取消 → `cancelled`；`attempt < max_attempts`
   且未到 `expires_at` → 退回 `queued`（`error_code=lease_lost`）；否则
   `failed`。
4. 电脑主动 `release`：退回 `queued`，`attempt` 回退 1，不算失败；已请求取消
   时直接 `cancelled`。
5. `complete` / `fail` 必须带当前租约；租约过期后再交结果一律 409
   `lease_invalid`，旧租约不能和新领取者冲突。
6. 取消：`queued` 直接 `cancelled`；`claimed` / `running` 先写
   `cancel_requested_at`，心跳返回 `cancel_requested=true`，电脑停止后调
   `cancel-ack`；电脑一直不回则租约到期时转 `cancelled`。
7. 过期：`queued` / `claimed` 到 `expires_at` 转 `expired`；`running` 不因过期
   中断，但素材 24 小时后照删，电脑必须在 `start` 前下载完。
8. 终态不再变化，唯一例外是 `failed → queued` 的用户重试：素材未过期、
   `attempt < max_attempts`、`error_code` 在可重试集合
   （`lease_lost` / `model_unavailable` / `provider_unavailable` /
   `device_offline` / `timeout` / `network_error` / `internal_error`）内。
9. 每台电脑同时最多 1 个未结束租约；已有 `claimed` / `running` 任务时再次
   `claim` 返回 409 `lease_busy`。

## 4. 错误码

| HTTP | `code` | 场景 |
|---|---|---|
| 400 | `secret_detected` | 标题或参数疑似密钥 / 令牌 |
| 404 | `not_found` | 任务 / 素材 / 设备不存在，或不属于当前账号 |
| 409 | `invalid_state_transition` | 当前状态不支持该转换 |
| 409 | `lease_invalid` | 租约缺失、令牌不符或已过期 |
| 409 | `lease_busy` | 本设备已有未结束租约 |
| 409 | `idempotency_conflict` | 同一幂等键提交了不同内容 |
| 409 | `blob_in_use` | 素材已被任务引用，不能删除 |
| 410 | `attachment_expired` | 素材已过期 / 已删除，任务不能建或不能重试 |
| 413 | `queue_quota_exceeded` | 个人配额超限，`data` 带 `used_bytes`、`limit_bytes` |
| 413 | `file_too_large` | 单文件超过 `FLUX_CLOUD_APP_QUEUE_MAX_FILE_MB` |
| 422 | `unsupported_kind` | 不在入队白名单 |
| 422 | `validation_error` | 参数校验失败 |
| 500 | `blob_corrupt` | 落盘文件缺失或解密 / sha256 校验失败 |
| 507 | `queue_storage_full` | 全站配额或磁盘水位不足，文案固定为「云端排队空间已满，请稍后或打开电脑处理」 |

## 5. 素材存储、配额与保存期

- 路径：`{FLUX_CLOUD_DATA_DIR}/app-queue/{user_id}/{blob_id}.bin`，目录 0700、
  文件 0600。写入先落 `.part`，成功后才原子改名；任何失败（超限、配额、
  客户端断开、磁盘错误）都会删除半成品，不留下任务或文件。
- 保存期：素材与任务都是 `FLUX_CLOUD_APP_QUEUE_TTL_HOURS`（默认 24 小时）。
- 个人配额：未删除素材合计 ≤ `FLUX_CLOUD_APP_QUEUE_USER_MB`（默认 200 MB）。
  任务进入 `succeeded` / `cancelled` / `expired` 时立刻删文件并标记
  `deleted_at`，配额立即释放；`failed` 保留到过期，留给重试。
- 单文件：≤ `FLUX_CLOUD_APP_QUEUE_MAX_FILE_MB`（默认 50 MB）。
- 全站：未删除素材合计 ≤ `FLUX_CLOUD_APP_QUEUE_TOTAL_MB`（默认 1024 MB），
  并复用 `app.storage.has_free_space()`（`FLUX_CLOUD_MIN_FREE_MB`，默认
  2048 MB）。任一不满足都返回 507 `queue_storage_full`。
- 上传时边写边计大小与 sha256，超限立即中断；不会把整份素材读进内存。

## 6. 落盘加密格式

AES-256-GCM，密钥由 `FLUX_CLOUD_SECRET_KEY` 经 HKDF-SHA256 派生
（`info=b"flux-app-queue-blob"`，无 salt）。为支持流式读写，文件按固定大小
分块，每块独立随机 12 字节 nonce、独立 16 字节 GCM tag，AAD 为文件头 magic：

```
magic       8 字节    b"FLUXQBL1"
chunk_size  4 字节    大端 uint32，明文块大小（默认 1048576）
重复直到 EOF：
  length    4 字节    大端 uint32，密文长度（明文长度 + 16）
  nonce    12 字节
  payload  length 字节 AESGCM(plaintext, nonce, aad=magic)
```

空文件只有文件头。`app_queue_blobs.enc_nonce` 记录首块 nonce 的十六进制，
便于排查；解密不依赖它。下载前会先完整解密一遍核对 `sha256`，再流式返回
明文；文件损坏或校验不一致返回 500 `blob_corrupt`。

依赖：`cryptography>=43`（`requirements.txt` 末尾）。

## 7. 后台清理（每 60 秒）

`queue-cleanup` 依次执行：

1. 租约到期的 `claimed` / `running`：按状态机第 3 条处理。
2. `queued` / `claimed` 到 `expires_at`：转 `expired`。
3. 过期素材，或所属任务已 `succeeded` / `cancelled` / `expired` 的素材：删文件
   并写 `deleted_at`。`failed` 的素材保留到 24 小时。
4. `purge_after`（终态后 7 天）已到：删除任务、事件、关联。
5. 删除 7 天前已标记删除的素材记录。
6. 兜底：删除没有数据库记录的孤立 `.bin`、超过 1 小时的 `.part`，以及注销
   账号后残留的记录（FK 级联未生效时）。
7. 空用户目录顺手删除。

测试里用底座的 `run_all_once()` 同步触发全部步骤；时间判断统一走
`app.mobile.packages.queue.timeutil.now()`，测试直接替换，不 sleep。

## 8. 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `FLUX_CLOUD_APP_QUEUE_LEASE_SEC` | 120 | 租约时长（秒） |
| `FLUX_CLOUD_APP_QUEUE_TTL_HOURS` | 24 | 任务与素材保存期（小时） |
| `FLUX_CLOUD_APP_QUEUE_USER_MB` | 200 | 每人未删除素材上限（MB） |
| `FLUX_CLOUD_APP_QUEUE_MAX_FILE_MB` | 50 | 单文件上限（MB） |
| `FLUX_CLOUD_APP_QUEUE_TOTAL_MB` | 1024 | 全站未删除素材上限（MB） |

磁盘水位复用现有 `FLUX_CLOUD_MIN_FREE_MB`。变量名与注释已追加到
`deploy/flux-cloud.env.example`。

## 9. 跨包事件

任务进入终态（`succeeded` / `failed` / `cancelled` / `expired`）时：

```python
emit(db, "queue.task_terminal", {
    "user_id": ...,
    "task_id": ...,
    "kind": ...,
    "title": ...,
    "status": "succeeded",
    "result": {...} | None,
    "error_code": ... | None,
    "error_message": ... | None,
})
```

通知包据此生成 `queue_done` / `queue_failed` / `queue_expired`；`cancelled` 也会
emit，由通知包决定不推送。没有订阅方时 emit 是无操作，队列包不依赖通知包存在。

## 10. 给 Flux 后端（电脑端）的对接说明

1. **什么时候拉**：后端启动且云端会话有效后立即 `pending` 一次；中转
   WebSocket 重连成功后立即一次；空闲时每 60 秒一次，`count > 0` 才 `claim`；
   一个任务结束后立刻再拉，直到为空；用户在桌面端点「立即处理」时拉一次。
   网络失败按 60 秒 → 最长 5 分钟的指数退避。
2. **领取**：`POST claim`，请求体 `{"kinds":["organize","create_doc",...],
   "max":1}`。把返回的 `lease_token` 只放在内存里，后续所有请求带
   `X-Flux-Lease`。每台电脑首版并发 1 个任务，已有租约时再领会 409
   `lease_busy`。
3. **下载素材**：按 `claim` 返回的 `blobs[].blob_id` 逐个下载，核对
   `X-Blob-Sha256` / 本地 sha256，再开始执行。素材必须在 `start` 前下载完，
   否则 24 小时后会被清理。
4. **心跳**：执行中每 30 秒 `heartbeat`，带 `stage`（如 `read` / `organize` /
   `save`）与 `progress`（0–100）。返回 `cancel_requested=true` 时停止执行，
   回滚未完成的写入，然后调 `cancel-ack`。
5. **完成 / 失败**：成功调 `complete`，`result` 至少带 `artifact_id`、
   `title`、`route`；失败调 `fail`，带机器可读的 `error_code`、已打码的
   `error_message` 和 `retryable`（是否允许自动退回排队）。结果与失败都必须
   在租约有效期内提交；租约过期后提交会被 409 `lease_invalid` 拒绝。
6. **幂等**：本地执行用 `task_id` 作为 `client_operation_id`。被重复领取时，
   如果本地已有结果，直接 `complete`，不要重复生成创作。`complete` 本身也按
   `task_id` 幂等，重复提交返回同一结果。
7. **关机 / 退出登录 / 关闭开关**：对持有的任务调 `release`；异常断电就依赖
   租约超时。退出流程最多等 3 秒。
8. **能力上报**：启动时调 `PUT /api/app/device/{id}/profile`（设备包提供）
   上报 `accepts_queue`、`queue_kinds`、版本；`pending` / `claim` 会自动刷新
   `last_queue_poll_at`。

## 11. 已知限制

- 首版每台电脑同时只处理 1 个任务，`claim` 的 `max` 只支持 1。
- 结果正文不存账号服务，只存 `artifact_id` / `title` / `route` 等路由信息；
  电脑再次离线时，App 打开结果页显示「电脑不在线，开机后可查看」。
- 素材不进入日志、不进入 `/api/auth/export`；注销账号时记录随 `user_id`
  级联删除，文件由清理循环删除。
