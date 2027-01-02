package top.qiuli55.flux.mobile.core.network.protocol

import kotlinx.serialization.KSerializer
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.serializer
import top.qiuli55.flux.mobile.core.common.FluxError
import top.qiuli55.flux.mobile.core.common.Outcome
import top.qiuli55.flux.mobile.core.common.failureOf
import top.qiuli55.flux.mobile.core.common.successOf

/**
 * 响应解码（04 第 1.3 节）。
 *
 * 同一个入口处理两类接口：
 * * 五段式信封：校验 `success`，取 `data` 与 `metadata`；
 * * 非信封（登录/续期、设备列表等）：把整个响应体当成业务数据。
 */
object ApiResponseDecoder {

    /** 通用入口；[retryAfterHeader] 用于 429 倒计时。 */
    fun <T> decode(
        httpStatus: Int,
        body: String,
        retryAfterHeader: String? = null,
        serializer: KSerializer<T>,
    ): Outcome<DecodedResponse<T>> {
        if (httpStatus !in 200..299) {
            return failureOf(FluxErrorMapper.fromHttp(httpStatus, body, retryAfterHeader))
        }
        if (body.isBlank()) {
            return failureOf(FluxError.EmptyResponse(httpStatus = httpStatus))
        }

        val root = runCatching { FluxJson.default.parseToJsonElement(body) }.getOrElse { error ->
            return failureOf(FluxError.InvalidResponse(cause = error))
        }

        val envelope = root as? JsonObject
        if (envelope == null || !envelope.containsKey("success")) {
            return decodePlain(root, serializer)
        }

        val success = (envelope["success"] as? JsonPrimitive)?.booleanOrNull ?: false
        if (!success) {
            val code = (envelope["code"] as? JsonPrimitive)?.contentOrNull.orEmpty()
            val message = FluxErrorMapper.readableMessage(root)
            val details = envelope["data"]?.takeUnless { it is JsonNull } ?: envelope["detail"]
            return failureOf(FluxErrorMapper.fromEnvelopeFailure(code, message, details))
        }

        val dataElement = envelope["data"]
        if (dataElement == null || dataElement is JsonNull) {
            return failureOf(FluxError.EmptyData(httpStatus = httpStatus))
        }
        val metadata = envelope["metadata"] as? JsonObject ?: JsonObject(emptyMap())
        val data = runCatching {
            FluxJson.default.decodeFromJsonElement(serializer, dataElement)
        }.getOrElse { error ->
            return failureOf(invalidStructure(error))
        }
        return successOf(DecodedResponse(data, metadata))
    }

    /** reified 便捷入口。 */
    inline fun <reified T> decode(
        httpStatus: Int,
        body: String,
        retryAfterHeader: String? = null,
    ): Outcome<DecodedResponse<T>> = decode(httpStatus, body, retryAfterHeader, serializer<T>())

    private fun <T> decodePlain(
        root: JsonElement,
        serializer: KSerializer<T>,
    ): Outcome<DecodedResponse<T>> {
        val data = runCatching {
            FluxJson.default.decodeFromJsonElement(serializer, root)
        }.getOrElse { error ->
            return failureOf(invalidStructure(error))
        }
        return successOf(DecodedResponse(data, JsonObject(emptyMap())))
    }

    private fun invalidStructure(error: Throwable): FluxError =
        FluxError.InvalidResponse(
            message = "服务端返回格式无法识别：${error.message ?: "未知结构"}",
            cause = error,
        )
}
