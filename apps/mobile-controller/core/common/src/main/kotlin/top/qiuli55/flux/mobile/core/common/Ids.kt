package top.qiuli55.flux.mobile.core.common

import java.util.UUID

private val UUID_V4_PATTERN = Regex(
    "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-4[0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$",
)

/** 是否为合法的 UUIDv4 字符串。 */
fun isUuidV4(raw: String): Boolean {
    if (!UUID_V4_PATTERN.matches(raw)) return false
    // 再用 JDK 校验一次版本与变体位，避免只看格式。
    val uuid = runCatching { UUID.fromString(raw) }.getOrNull() ?: return false
    return uuid.version() == 4 && uuid.variant() == 2
}

/** 生成一个 UUIDv4 字符串。 */
fun randomUuidV4(): String = UUID.randomUUID().toString()

/**
 * 发送消息的客户端幂等键。
 *
 * 提交瞬间生成，重试（含 401 续期后的重发）沿用同一个值；服务端用它去重，
 * 请求体 `client_message_id` 与请求头 `Idempotency-Key` 必须同值（5.2.3）。
 */
@JvmInline
value class ClientMessageId private constructor(val value: String) {

    override fun toString(): String = value

    companion object {
        /** 生成新的 UUIDv4。 */
        fun random(): ClientMessageId = ClientMessageId(randomUuidV4())

        /** 解析用户/持久化数据中的值；不是 UUIDv4 时返回 null。 */
        fun parse(raw: String): ClientMessageId? =
            raw.trim().takeIf(::isUuidV4)?.let(::ClientMessageId)

        /** 解析并校验；非法时抛 [IllegalArgumentException]。 */
        fun parseOrThrow(raw: String): ClientMessageId =
            parse(raw) ?: throw IllegalArgumentException("ClientMessageId 必须是 UUIDv4：$raw")
    }
}

/**
 * 写操作的本地 operation ID（05 第 9 节）。
 *
 * 每次用户发起的写操作生成并持久化，用于「待核对」时查询服务端结果；
 * 与 [ClientMessageId] 分开，避免把「一条消息」与「一次操作」混为一谈。
 */
@JvmInline
value class OperationId private constructor(val value: String) {

    override fun toString(): String = value

    companion object {
        /** 生成新的 UUIDv4。 */
        fun random(): OperationId = OperationId(randomUuidV4())

        /** 解析持久化的值；不是 UUIDv4 时返回 null。 */
        fun parse(raw: String): OperationId? =
            raw.trim().takeIf(::isUuidV4)?.let(::OperationId)

        /** 解析并校验；非法时抛 [IllegalArgumentException]。 */
        fun parseOrThrow(raw: String): OperationId =
            parse(raw) ?: throw IllegalArgumentException("OperationId 必须是 UUIDv4：$raw")
    }
}
