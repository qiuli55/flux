package top.qiuli55.flux.mobile.core.network.protocol

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

/**
 * 五段式响应信封（04 第 1.3 节）。
 *
 * 注意：真正解码时先解析成 [kotlinx.serialization.json.JsonElement] 再取 `data`，
 * 这样同一个函数既能处理信封接口，也能处理登录/设备列表这类非信封接口。
 */
@Serializable
data class ApiEnvelope<T>(
    val success: Boolean = false,
    val code: String = "",
    val message: String = "",
    val data: T? = null,
    val metadata: JsonObject = JsonObject(emptyMap()),
)

/** 解码后的业务数据与信封 metadata（分页游标、计数等）。 */
data class DecodedResponse<T>(
    val data: T,
    val metadata: JsonObject = JsonObject(emptyMap()),
)
