package top.qiuli55.flux.mobile.core.network.sse

/**
 * SSE 重连退避（02 第 6.3 节）：1 → 2 → 4 → 8 → 15 → 15 秒，最多 6 次。
 */
object SseBackoff {

    /** 最多重连次数。 */
    const val MAX_ATTEMPTS: Int = 6

    /** 单次最大退避。 */
    const val MAX_DELAY_MILLIS: Long = 15_000

    private val DELAYS = longArrayOf(1_000, 2_000, 4_000, 8_000, 15_000, 15_000)

    /**
     * 第 [attempt] 次重连前的等待时间（从 1 开始）。
     * 超过 [MAX_ATTEMPTS] 返回 null，表示放弃。
     */
    fun delayMillis(attempt: Int): Long? =
        if (attempt in 1..MAX_ATTEMPTS) DELAYS[attempt - 1] else null

    /** 是否还允许继续重连。 */
    fun shouldRetry(attempt: Int): Boolean = delayMillis(attempt) != null
}
