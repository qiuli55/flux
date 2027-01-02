package top.qiuli55.flux.mobile.core.network.protocol

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import top.qiuli55.flux.mobile.core.common.FluxError
import top.qiuli55.flux.mobile.core.common.ValidationIssue

/**
 * 把 HTTP 状态与错误体映射成 [FluxError]（04 第 1.5 节）。
 *
 * 文案解析顺序与参考客户端一致：
 * 信封 `message` → `error_description` → `error` → `detail`（字符串或校验列表）
 * → 按 HTTP 状态的兜底文案。
 */
object FluxErrorMapper {

    /** 从原始响应体映射错误；解析失败也能给出兜底文案。 */
    fun fromHttp(
        status: Int,
        body: String,
        retryAfterHeader: String? = null,
    ): FluxError {
        val root = body.takeIf { it.isNotBlank() }
            ?.let { runCatching { FluxJson.default.parseToJsonElement(it) }.getOrNull() }
        return fromJson(status, root, retryAfterHeader)
    }

    /** 从已解析的 JSON 映射错误。 */
    fun fromJson(
        status: Int,
        root: JsonElement?,
        retryAfterHeader: String? = null,
    ): FluxError {
        val obj = root as? JsonObject
        val code = obj?.string("code").orEmpty()
        val message = readableMessage(root)
        val details = obj?.let { errorDetails(it) }
        val retryAfter = parseRetryAfterSeconds(retryAfterHeader)
            ?: obj?.string("retry_after_seconds")?.toLongOrNull()
            ?: (obj?.get("data") as? JsonObject)?.string("retry_after_seconds")?.toLongOrNull()
        return fromCode(status, code, message, details, retryAfter)
    }

    /** 2xx 但信封 `success=false`：按错误码反推语义。 */
    fun fromEnvelopeFailure(
        code: String,
        message: String,
        details: JsonElement?,
    ): FluxError {
        val status = httpStatusForCode(code) ?: 500
        return fromCode(status, code, message, details, null)
    }

    /** 按 HTTP 状态与错误码构造错误。 */
    fun fromCode(
        status: Int,
        code: String,
        message: String,
        details: JsonElement? = null,
        retryAfterSeconds: Long? = null,
    ): FluxError {
        val effectiveCode = code.ifBlank { defaultCode(status) }
        val text = message.ifBlank { fallbackMessage(status) }
        return when (status) {
            400 -> FluxError.InvalidRequest(effectiveCode, text, status)
            401 -> FluxError.Unauthenticated(effectiveCode, text, status)
            403 -> FluxError.PermissionDenied(effectiveCode, text, status)
            404 -> FluxError.NotFound(effectiveCode, text, status)
            409 -> FluxError.Conflict(effectiveCode, text, status)
            422 -> FluxError.Validation(
                issues = parseValidationIssues(details),
                code = effectiveCode,
                message = text,
                httpStatus = status,
            )
            429 -> FluxError.RateLimited(retryAfterSeconds, effectiveCode, text, status)
            502 -> FluxError.ProviderUnavailable(effectiveCode, text, status)
            503 -> FluxError.ServiceUnavailable(effectiveCode, text, status)
            504 -> FluxError.Timeout(
                message = text,
                httpStatus = status,
                code = effectiveCode,
            )
            in 500..599 -> FluxError.Server(status, effectiveCode, text)
            else -> FluxError.Unknown(effectiveCode, text, status)
        }
    }

    /** 解析 `Retry-After`（秒）；HTTP 日期形式暂不支持，返回 null。 */
    fun parseRetryAfterSeconds(value: String?): Long? =
        value?.trim()?.toLongOrNull()?.takeIf { it >= 0 }

    /** 从 `data` / `detail` 解析 422 字段错误。 */
    fun parseValidationIssues(element: JsonElement?): List<ValidationIssue> = when (element) {
        null, JsonNull -> emptyList()
        is JsonArray -> element.mapNotNull(::issueFrom)
        is JsonObject -> listOfNotNull(issueFrom(element))
        is JsonPrimitive -> element.contentOrNull
            ?.trim()
            ?.takeIf { it.isNotEmpty() }
            ?.let { listOf(ValidationIssue(message = it)) }
            .orEmpty()
        else -> emptyList()
    }

    /** 读取可展示的错误文案。 */
    fun readableMessage(root: JsonElement?): String {
        val obj = root as? JsonObject ?: return ""
        obj.string("message")?.let { return it }
        obj.string("error_description")?.let { return it }
        obj.string("error")?.let { return it }
        return when (val detail = obj["detail"]) {
            is JsonPrimitive -> detail.contentOrNull?.trim().orEmpty()
            is JsonArray -> {
                val parts = parseValidationIssues(detail).map(::issueText).filter { it.isNotEmpty() }
                if (parts.isEmpty()) "" else "请求参数校验失败：" + parts.distinct().joinToString("；")
            }
            is JsonObject -> parseValidationIssues(detail).firstOrNull()?.let(::issueText).orEmpty()
            else -> ""
        }
    }

    /** 默认错误码（与服务端一致）。 */
    fun defaultCode(status: Int): String = when (status) {
        400 -> "bad_request"
        401 -> "unauthenticated"
        403 -> "permission_denied"
        404 -> "not_found"
        409 -> "conflict"
        422 -> "validation_error"
        429 -> "rate_limited"
        502 -> "provider_error"
        503 -> "provider_unavailable"
        504 -> "provider_timeout"
        in 500..599 -> "internal_error"
        else -> "http_$status"
    }

    /** 按 HTTP 状态的兜底文案。 */
    fun fallbackMessage(status: Int): String = when (status) {
        400 -> "请求参数有误（HTTP 400）"
        401 -> "登录状态已失效，请重新登录"
        403 -> "没有权限执行这个操作"
        404 -> "内容不存在或已被删除"
        409 -> "资源状态已变化，请刷新后重试"
        422 -> "请求参数校验失败"
        429 -> "请求过于频繁，请稍后再试"
        in 500..599 -> "服务暂时不可用，请稍后再试"
        else -> "请求失败（HTTP $status）"
    }

    private fun httpStatusForCode(code: String): Int? = when (code) {
        "bad_request" -> 400
        "unauthenticated" -> 401
        "permission_denied", "forbidden" -> 403
        "not_found", "connector_not_registered" -> 404
        "conflict", "invalid_state_transition", "artifact_conflict", "design_conflict",
        "operation_conflict",
        -> 409
        "validation_error" -> 422
        "rate_limited" -> 429
        "provider_error", "provider_auth_error", "provider_bad_request" -> 502
        "provider_not_configured", "configuration_error", "provider_unavailable",
        "provider_rate_limited", "design_studio_unavailable", "not_ready",
        -> 503
        "provider_timeout" -> 504
        "internal_error", "apply_failed" -> 500
        else -> null
    }

    private fun errorDetails(obj: JsonObject): JsonElement? {
        val data = obj["data"]
        if (data != null && data !is JsonNull) return data
        return obj["detail"]
    }

    private fun issueFrom(element: JsonElement): ValidationIssue? = when (element) {
        is JsonObject -> {
            val message = element.string("msg") ?: element.string("message") ?: return null
            val field = (element["loc"] as? JsonArray)
                ?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
                ?.filterNot { it in setOf("body", "query", "path") }
                ?.joinToString(".")
                ?.takeIf { it.isNotBlank() }
            ValidationIssue(field = field, message = message)
        }
        is JsonPrimitive -> element.contentOrNull
            ?.trim()
            ?.takeIf { it.isNotEmpty() }
            ?.let { ValidationIssue(message = it) }
        else -> null
    }

    private fun issueText(issue: ValidationIssue): String =
        issue.field?.let { "$it：${issue.message}" } ?: issue.message

    private fun JsonObject.string(key: String): String? =
        (this[key] as? JsonPrimitive)
            ?.contentOrNull
            ?.trim()
            ?.takeIf { it.isNotEmpty() }

    /** 供测试与调用方判断信封 success。 */
    internal fun JsonObject.isSuccess(): Boolean =
        (this["success"] as? JsonPrimitive)?.booleanOrNull ?: false
}
