package top.qiuli55.flux.mobile.core.model

/**
 * 服务端枚举的客户端表示：已知值 + 未知原值。
 *
 * 服务端新增枚举值时不能导致客户端崩溃（04 第 18.1 节）：界面按 [Unknown] 走降级分支，
 * 同时保留 [Unknown.raw] 供日志与后续版本识别。
 */
sealed interface Known<out T> {
    /** 客户端认识的值。 */
    data class Value<T>(val value: T) : Known<T>

    /** 客户端不认识的值，原样保留服务端字符串。 */
    data class Unknown(val raw: String) : Known<Nothing>

    companion object {
        /** 把服务端字符串映射为已知值；映射失败时返回 [Unknown]。 */
        fun <T> of(raw: String?, parse: (String) -> T?): Known<T>? {
            if (raw == null) return null
            val parsed = parse(raw)
            return if (parsed == null) Unknown(raw) else Value(parsed)
        }
    }
}

/** 已知值时返回它，[Known.Unknown] 时返回 null。 */
fun <T> Known<T>.valueOrNull(): T? = (this as? Known.Value)?.value

/** [Known.Unknown] 时返回服务端原值，已知值时返回 null。 */
fun Known<*>.unknownRawOrNull(): String? = (this as? Known.Unknown)?.raw
