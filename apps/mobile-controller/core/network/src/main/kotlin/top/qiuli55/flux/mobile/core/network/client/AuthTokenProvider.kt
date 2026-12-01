package top.qiuli55.flux.mobile.core.network.client

import top.qiuli55.flux.mobile.core.common.Clock

/**
 * 一次 access token 快照。
 *
 * @property value Bearer 令牌明文；只在内存与请求头中使用，禁止写日志。
 * @property expiresAtEpochMillis 本机换算的到期时间；未知时 null（只依赖 401 续期）。
 */
data class AuthToken(
    val value: String,
    val expiresAtEpochMillis: Long? = null,
) {
    /** 距到期是否不足 [skewMillis]；到期时间未知时返回 false。 */
    fun isExpiringSoon(clock: Clock, skewMillis: Long = AUTH_REFRESH_SKEW_MILLIS): Boolean {
        val expiresAt = expiresAtEpochMillis ?: return false
        return expiresAt - clock.nowEpochMillis() < skewMillis
    }
}

/** 提前续期窗口：04 第 1.4 节要求到期前 120 秒续期。 */
const val AUTH_REFRESH_SKEW_MILLIS: Long = 120_000

/** 续期结果。 */
enum class AuthRefreshResult {
    /** 已获得新令牌。 */
    REFRESHED,

    /** refresh token 已失效，账号会话进入「已过期」。 */
    SIGNED_OUT,

    /** 网络或服务端临时失败，可稍后重试。 */
    FAILED,
}

/**
 * 访问令牌提供者。
 *
 * 实现归 FE-04（TokenStore）：负责安全存储、到期时间与 refresh token。
 * 本包只调用；并发合并与 401 重放由 [AuthInterceptor] 负责。
 */
interface AuthTokenProvider {

    /** 当前令牌快照；未登录返回 null。 */
    fun current(): AuthToken?

    /**
     * 用 refresh token 续期。
     *
     * 调用方（[AuthInterceptor]）保证同一时刻最多一个续期请求；
     * 这里不需要再做并发合并。
     */
    suspend fun refresh(): AuthRefreshResult

    /** 未接入令牌存储时的空实现：永远未登录、续期直接失败。 */
    object None : AuthTokenProvider {
        override fun current(): AuthToken? = null

        override suspend fun refresh(): AuthRefreshResult = AuthRefreshResult.SIGNED_OUT
    }
}
