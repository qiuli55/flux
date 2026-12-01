package top.qiuli55.flux.mobile.core.model

// FE-04 基线：标识类型先放在 :core:model，避免本段改动 :core:common。
// docs/ENGINEERING.md 5.1.2 把 ClientMessageId、OperationId 归 :core:common；
// 等 :core:common 提供同名类型后，这里改为 typealias 并删除实现（不改变调用方签名）。

/** 账号云 user.id。 */
@JvmInline
value class AccountId(val value: String)

/** 账号云 device_id。 */
@JvmInline
value class DeviceId(val value: String)

/** 对话（任务）UUID。 */
@JvmInline
value class TaskId(val value: String)

/** 服务端消息 UUID。 */
@JvmInline
value class MessageId(val value: String)

/** 本地生成的 UUID v4。 */
@JvmInline
value class LocalId(val value: String)

/** 幂等操作 ID（04 第 6.12 节）。 */
@JvmInline
value class OperationId(val value: String)

/** 发送消息的客户端幂等键；重试时沿用同一个值（04 第 6.12 节）。 */
@JvmInline
value class ClientMessageId(val value: String)
