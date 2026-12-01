package top.qiuli55.flux.mobile.core.network.client

import java.util.concurrent.atomic.AtomicLong
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import okhttp3.Interceptor
import okhttp3.Request
import okhttp3.Response
import okio.Buffer
import top.qiuli55.flux.mobile.core.common.Clock
import top.qiuli55.flux.mobile.core.network.catalog.ReplayPolicy

/** 哪些请求需要附加 Bearer 令牌。 */
enum class AuthPolicy {
    /** Flux 后端：所有请求都需要（健康检查也接受令牌）。 */
    ALWAYS,

    /** 账号服务：只有显式打了 [AuthRequired] 标记的请求（设备列表、web-session）。 */
    IF_TAGGED,
}

/** 请求需要账号令牌的标记。 */
object AuthRequired

/**
 * 鉴权拦截器（04 第 1.4 节、ENGINEERING 5.2.3）。
 *
 * * 发请求前距到期不足 120 秒则续期；
 * * 并发续期只执行一次（Mutex + 代次）；
 * * 收到 401 强制续期一次：
 *   - GET 重发一次；
 *   - 写请求默认不重发；
 *   - 只有登记为 [ReplayPolicy.ONCE_AFTER_REFRESH] 且请求体 `client_message_id`
 *     与请求头 `Idempotency-Key` 同值时，才重发一次。
 */
class AuthInterceptor(
    private val tokenProvider: AuthTokenProvider,
    private val clock: Clock,
    private val endpointMatcher: EndpointMatcher,
    private val authPolicy: AuthPolicy = AuthPolicy.ALWAYS,
) : Interceptor {

    private val refreshMutex = Mutex()
    private val refreshGeneration = AtomicLong(0)

    /** 最近一次续期是否成功；只在持有 [refreshMutex] 时读写。 */
    private var lastRefreshSucceeded = false

    override fun intercept(chain: Interceptor.Chain): Response {
        val original = chain.request()
        val requiresAuth = authPolicy == AuthPolicy.ALWAYS ||
            original.tag(AuthRequired::class.java) != null

        var request = original
        if (requiresAuth) {
            refreshProactivelyIfNeeded()
            request = attachToken(original)
        }

        val response = chain.proceed(request)
        if (!requiresAuth || response.code != 401) return response

        val usedToken = request.header("Authorization")
            ?.removePrefix("Bearer ")
            ?.trim()
            ?.takeIf { it.isNotEmpty() }
        if (!runBlocking { refreshAfterUnauthorized(usedToken) }) return response

        val endpoint = endpointMatcher.resolve(original)
        val retryable = when {
            original.method.equals("GET", ignoreCase = true) -> true
            endpoint?.replay == ReplayPolicy.ONCE_AFTER_REFRESH &&
                hasMatchingClientMessageId(request) -> true
            else -> false
        }
        if (!retryable) return response

        // 重发前关闭旧响应，避免连接泄漏；重发请求沿用同一个 Idempotency-Key。
        response.close()
        return chain.proceed(attachToken(original))
    }

    /** 发请求前检查到期时间；失败时继续用旧令牌，让 401 路径兜底。 */
    private fun refreshProactivelyIfNeeded() {
        val token = tokenProvider.current() ?: return
        if (!token.isExpiringSoon(clock)) return
        runBlocking { refreshOnce(force = false, staleToken = token.value) }
    }

    /** 401 后强制续期；并发调用只真正续期一次。 */
    private suspend fun refreshAfterUnauthorized(staleToken: String?): Boolean =
        refreshOnce(force = true, staleToken = staleToken)

    private suspend fun refreshOnce(force: Boolean, staleToken: String?): Boolean {
        val generationAtEntry = refreshGeneration.get()
        return refreshMutex.withLock {
            // 等锁期间别的请求已经尝试过续期：无论成功失败都复用结果，保证只续一次。
            if (refreshGeneration.get() != generationAtEntry) return@withLock lastRefreshSucceeded

            val current = tokenProvider.current()
            if (!force && current != null && !current.isExpiringSoon(clock)) {
                // 提前续期：别人已经换过新令牌。
                lastRefreshSucceeded = true
                refreshGeneration.incrementAndGet()
                return@withLock true
            }
            if (force && staleToken != null && current != null && current.value != staleToken) {
                // 401 请求发出后令牌已被别的请求换掉。
                lastRefreshSucceeded = true
                refreshGeneration.incrementAndGet()
                return@withLock true
            }

            val succeeded = when (tokenProvider.refresh()) {
                AuthRefreshResult.REFRESHED -> true
                AuthRefreshResult.SIGNED_OUT,
                AuthRefreshResult.FAILED,
                -> false
            }
            lastRefreshSucceeded = succeeded
            refreshGeneration.incrementAndGet()
            succeeded
        }
    }

    private fun attachToken(request: Request): Request {
        val token = tokenProvider.current()
        val builder = request.newBuilder()
        if (token == null || token.value.isBlank()) {
            builder.removeHeader("Authorization")
        } else {
            builder.header("Authorization", "Bearer ${token.value}")
        }
        return builder.build()
    }

    /**
     * 请求体是否带 `client_message_id` 且与 `Idempotency-Key` 同值。
     *
     * 只对发送消息类端点调用；请求体是小的 JSON，可以安全地读进内存。
     */
    private fun hasMatchingClientMessageId(request: Request): Boolean {
        val header = request.header("Idempotency-Key")?.trim().orEmpty()
        if (header.isEmpty()) return false

        val body = request.body ?: return false
        if (body.isOneShot() || body.isDuplex()) return false

        val text = runCatching {
            val buffer = Buffer()
            body.writeTo(buffer)
            buffer.readUtf8()
        }.getOrNull() ?: return false

        val clientMessageId = runCatching {
            val root = Json.parseToJsonElement(text) as? JsonObject ?: return false
            (root["client_message_id"] as? JsonPrimitive)?.contentOrNull
        }.getOrNull() ?: return false

        return clientMessageId == header
    }
}
