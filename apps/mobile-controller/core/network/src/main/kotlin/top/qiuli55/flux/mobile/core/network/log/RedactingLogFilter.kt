package top.qiuli55.flux.mobile.core.network.log

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.Headers
import okhttp3.Interceptor
import okhttp3.Response

/**
 * 日志脱敏（05 第 5.3 节第 4 条、04 第 18.3 节）。
 *
 * 令牌、密码、验证码、OAuth code/state、API key 等一律打码；
 * 不打印请求体与响应体，只允许打印方法、路径、状态码与请求 ID。
 */
class RedactingLogFilter(
    private val mask: String = DEFAULT_MASK,
) {

    /** 对任意日志行做兜底脱敏；解析失败也会尽力打码。 */
    fun filter(line: String): String {
        var result = line

        result = HEADER_PAIR.replace(result) { match ->
            val prefix = match.groupValues[1]
            val name = match.groupValues[2]
            val value = match.groupValues[3]
            "$prefix$name: ${maskHeaderValue(name, value)}"
        }
        result = BEARER_TOKEN.replace(result, "$1$mask")
        result = JSON_STRING_PAIR.replace(result) { match ->
            "${match.groupValues[1]}\"$mask\""
        }
        result = JSON_PRIMITIVE_PAIR.replace(result) { match ->
            "${match.groupValues[1]}$mask"
        }
        result = QUERY_PAIR.replace(result) { match ->
            "${match.groupValues[1]}$mask"
        }
        return result
    }

    /** 递归打码 JSON 中敏感字段的值；非 JSON 时退回 [filter]。 */
    fun redactJson(text: String): String {
        val root = runCatching { Json.parseToJsonElement(text) }.getOrNull()
            ?: return filter(text)
        return redactElement(root).toString()
    }

    /** 打码请求/响应头中的敏感字段。 */
    fun redactHeaders(headers: Headers): Headers {
        val builder = Headers.Builder()
        for ((name, value) in headers) {
            builder.add(name, if (isSensitiveKey(name)) maskHeaderValue(name, value) else value)
        }
        return builder.build()
    }

    private fun redactElement(element: JsonElement): JsonElement = when (element) {
        is JsonObject -> JsonObject(
            element.mapValues { (key, value) ->
                if (isSensitiveKey(key)) JsonPrimitive(mask) else redactElement(value)
            },
        )
        is JsonArray -> JsonArray(element.map(::redactElement))
        else -> element
    }

    private fun maskHeaderValue(name: String, value: String): String {
        val trimmed = value.trim()
        return if (
            name.lowercase() == "authorization" &&
            trimmed.startsWith("Bearer ", ignoreCase = true)
        ) {
            "Bearer $mask"
        } else {
            mask
        }
    }

    companion object {
        /** 默认打码文本。 */
        const val DEFAULT_MASK: String = "***"

        private val SENSITIVE_KEYS = setOf(
            "authorization",
            "proxy_authorization",
            "cookie",
            "set_cookie",
            "token",
            "access_token",
            "refresh_token",
            "id_token",
            "code",
            "code_verifier",
            "authorization_code",
            "state",
            "password",
            "new_password",
            "current_password",
            "api_key",
            "apikey",
            "x_api_key",
            "secret",
            "client_secret",
            "private_key",
        )

        private val SENSITIVE_SUFFIXES = listOf("_token", "_secret", "_password")

        private const val NAME =
            "(?:authorization[_-]?code|authorization|proxy-authorization|cookie|set-cookie|x-api-key|" +
                "api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|token|" +
                "code[_-]?verifier|code|state|password|new[_-]?password|current[_-]?password|" +
                "client[_-]?secret|secret|private[_-]?key)"

        private const val HEADER_NAME =
            "(?:authorization|proxy-authorization|cookie|set-cookie|x-api-key|api-key)"

        private val HEADER_PAIR = Regex(
            "(?im)(^\\s*)($HEADER_NAME)\\s*:\\s*([^\\r\\n]+)",
        )
        private val BEARER_TOKEN = Regex("(?i)(Bearer\\s+)[A-Za-z0-9._~+/=-]+")
        private val JSON_STRING_PAIR = Regex(
            "(?i)(\"$NAME\"\\s*:\\s*)\"(?:\\\\.|[^\"\\\\])*\"",
        )
        private val JSON_PRIMITIVE_PAIR = Regex(
            "(?i)(\"$NAME\"\\s*:\\s*)(?:-?\\d+(?:\\.\\d+)?|true|false|null)",
        )
        private val QUERY_PAIR = Regex(
            "(?i)((?:^|[?&;,\\s])$NAME=)([^&\\s;#]+)",
        )

        /** 字段名是否敏感；大小写与 `-`/`_` 不敏感。 */
        fun isSensitiveKey(key: String): Boolean {
            val normalized = key.trim().lowercase().replace('-', '_')
            return normalized in SENSITIVE_KEYS ||
                SENSITIVE_SUFFIXES.any { normalized.endsWith(it) }
        }
    }
}

/**
 * 安全日志拦截器：只打印一行元信息，不碰请求体/响应体。
 *
 * 默认 [logger] 为空实现；生产由 FE-04/日志设施注入。
 */
class SafeHttpLoggingInterceptor(
    private val logger: (String) -> Unit = {},
    private val filter: RedactingLogFilter = RedactingLogFilter(),
) : Interceptor {

    override fun intercept(chain: Interceptor.Chain): Response {
        val request = chain.request()
        val response = chain.proceed(request)
        val line = buildString {
            append(request.method).append(' ').append(request.url)
            append(" -> ").append(response.code)
            request.header("X-Request-Id")?.let { append(" X-Request-Id=").append(it) }
        }
        logger(filter.filter(line))
        return response
    }
}
