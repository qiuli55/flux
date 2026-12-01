package top.qiuli55.flux.mobile.core.network.client

import okhttp3.Interceptor
import okhttp3.Response
import top.qiuli55.flux.mobile.core.common.randomUuidV4

private val WRITE_METHODS = setOf("POST", "PUT", "PATCH", "DELETE")

/**
 * 公共请求头（04 第 1.2 节）：
 *
 * * `Accept: application/json`（SSE 调用方已设置 `text/event-stream` 时不覆盖）；
 * * `X-Request-Id`：每个请求一个 UUID，用于排查；
 * * `X-Flux-Client: android/{versionName}`；
 * * 写请求自动补 `Idempotency-Key`；调用方显式传入时保持原值（发送消息必须与
 *   请求体 `client_message_id` 同值）。
 */
class FluxHeadersInterceptor(
    appVersion: String = "dev",
) : Interceptor {

    private val clientHeader: String =
        "android/${appVersion.trim().ifBlank { "unknown" }}"

    override fun intercept(chain: Interceptor.Chain): Response {
        val original = chain.request()
        val builder = original.newBuilder()

        if (original.header("Accept") == null) {
            builder.header("Accept", "application/json")
        }
        if (original.header("X-Request-Id") == null) {
            builder.header("X-Request-Id", randomUuidV4())
        }
        if (original.header("X-Flux-Client") == null) {
            builder.header("X-Flux-Client", clientHeader)
        }
        val isWrite = original.body != null && original.method.uppercase() in WRITE_METHODS
        if (isWrite && original.header("Idempotency-Key") == null) {
            builder.header("Idempotency-Key", randomUuidV4())
        }

        return chain.proceed(builder.build())
    }
}
