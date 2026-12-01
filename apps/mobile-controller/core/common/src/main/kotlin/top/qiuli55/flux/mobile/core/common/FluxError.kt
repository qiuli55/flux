package top.qiuli55.flux.mobile.core.common

/**
 * 写操作失败后服务端是否可能已经写入。
 *
 * 04 第 1.5 节：只有能确定服务端未写入时才显示「失败，可重试」；
 * 不确定时必须进入「待核对」，由调用方用 operation ID / client_message_id 核对。
 */
enum class WriteSafety {
    /** 服务端明确拒绝（鉴权在业务处理之前、4xx 校验失败等），可以安全重试。 */
    SAFE_TO_RETRY,

    /** 无法确定服务端是否已写入（网络中断、超时、5xx、响应无法解析等）。 */
    NEEDS_RECONCILIATION,
}

/** 422 校验错误中的一条字段错误。 */
data class ValidationIssue(
    /** 字段路径，例如 `description`；无法定位时为 null。 */
    val field: String? = null,
    val message: String = "",
)

/**
 * 网络与接口错误的统一模型（04 第 1.5 节）。
 *
 * [code] 优先保留服务端错误码；没有服务端码时使用客户端码
 * （`network_error`、`invalid_response`、`empty_response`、`empty_data`）。
 */
sealed class FluxError(
    open val code: String,
    override val message: String,
    open val httpStatus: Int? = null,
    override val cause: Throwable? = null,
) : Exception(message, cause) {

    /** 写操作失败后的处理策略。 */
    abstract val writeSafety: WriteSafety

    /** 连接失败、DNS 失败、连接被重置等。 */
    data class Network(
        override val cause: Throwable? = null,
        override val message: String = "网络连接失败",
    ) : FluxError("network_error", message, cause = cause) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 连接超时、读取超时、504 provider_timeout。 */
    data class Timeout(
        override val cause: Throwable? = null,
        override val message: String = "请求超时",
        override val httpStatus: Int? = null,
        override val code: String = "timeout",
    ) : FluxError(code, message, httpStatus, cause) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 401；鉴权在业务处理之前，写操作可以安全重试。 */
    data class Unauthenticated(
        override val code: String = "unauthenticated",
        override val message: String = "登录状态已失效，请重新登录",
        override val httpStatus: Int? = 401,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.SAFE_TO_RETRY
    }

    /** 403。 */
    data class PermissionDenied(
        override val code: String = "permission_denied",
        override val message: String = "没有权限执行这个操作",
        override val httpStatus: Int? = 403,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.SAFE_TO_RETRY
    }

    /** 404 / connector_not_registered。 */
    data class NotFound(
        override val code: String = "not_found",
        override val message: String = "内容不存在或已被删除",
        override val httpStatus: Int? = 404,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.SAFE_TO_RETRY
    }

    /** 400 bad_request。 */
    data class InvalidRequest(
        override val code: String = "bad_request",
        override val message: String = "请求参数有误",
        override val httpStatus: Int? = 400,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.SAFE_TO_RETRY
    }

    /** 409 conflict / invalid_state_transition / artifact_conflict / design_conflict。 */
    data class Conflict(
        override val code: String = "conflict",
        override val message: String = "资源状态已变化，请刷新后重试",
        override val httpStatus: Int? = 409,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.SAFE_TO_RETRY
    }

    /** 422 validation_error。 */
    data class Validation(
        val issues: List<ValidationIssue> = emptyList(),
        override val code: String = "validation_error",
        override val message: String = "请求参数校验失败",
        override val httpStatus: Int? = 422,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.SAFE_TO_RETRY
    }

    /** 429 rate_limited；[retryAfterSeconds] 来自 `Retry-After` 或 `data.retry_after_seconds`。 */
    data class RateLimited(
        val retryAfterSeconds: Long? = null,
        override val code: String = "rate_limited",
        override val message: String = "请求过于频繁，请稍后再试",
        override val httpStatus: Int? = 429,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.SAFE_TO_RETRY
    }

    /** 502 provider_error / provider_auth_error / provider_bad_request。 */
    data class ProviderUnavailable(
        override val code: String = "provider_error",
        override val message: String = "模型服务暂时不可用",
        override val httpStatus: Int? = 502,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 503 各类服务不可用 / 未就绪。 */
    data class ServiceUnavailable(
        override val code: String = "provider_unavailable",
        override val message: String = "服务暂时不可用",
        override val httpStatus: Int? = 503,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 其余 5xx（500 internal_error / apply_failed 等）。 */
    data class Server(
        override val httpStatus: Int = 500,
        override val code: String = "internal_error",
        override val message: String = "出了点问题，请稍后再试",
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 响应不是合法 JSON，或结构不符合接口约定。 */
    data class InvalidResponse(
        override val message: String = "服务端返回格式无法识别",
        override val cause: Throwable? = null,
    ) : FluxError("invalid_response", message, cause = cause) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 2xx 但响应体为空。 */
    data class EmptyResponse(
        override val message: String = "服务端返回为空",
        override val httpStatus: Int? = null,
    ) : FluxError("empty_response", message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 信封 success=true 但缺少 data。 */
    data class EmptyData(
        override val message: String = "服务端响应缺少 data",
        override val httpStatus: Int? = null,
    ) : FluxError("empty_data", message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 协程取消或主动断开。 */
    data class Cancelled(
        override val message: String = "操作已取消",
    ) : FluxError("cancelled", message) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }

    /** 未归类的错误；保留原始服务端码便于排查。 */
    data class Unknown(
        override val code: String = "unknown_error",
        override val message: String = "请求失败",
        override val httpStatus: Int? = null,
    ) : FluxError(code, message, httpStatus) {
        override val writeSafety: WriteSafety = WriteSafety.NEEDS_RECONCILIATION
    }
}
