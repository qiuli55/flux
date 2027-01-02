package top.qiuli55.flux.mobile.core.network.sse

import java.util.concurrent.atomic.AtomicLong

/**
 * SSE 心跳看门狗（02 第 6.3 节）。
 *
 * 服务端 15 秒无事件时发 `: keep-alive`；App 在 45 秒完全没有收到任何字节时
 * 判定连接已断开并重连。
 */
class SseHeartbeatMonitor(
    lastActivityMillis: Long,
    private val timeoutMillis: Long = DEFAULT_TIMEOUT_MILLIS,
) {

    private val lastActivity = AtomicLong(lastActivityMillis)

    /** 收到任意一行（含注释心跳）时调用。 */
    fun onActivity(nowMillis: Long) {
        lastActivity.set(nowMillis)
    }

    /** 是否已超过 [timeoutMillis] 没有任何活动。 */
    fun isStalled(nowMillis: Long): Boolean =
        nowMillis - lastActivity.get() >= timeoutMillis

    /** 距离判定断开还剩多少毫秒。 */
    fun millisUntilTimeout(nowMillis: Long): Long =
        (lastActivity.get() + timeoutMillis - nowMillis).coerceAtLeast(0)

    companion object {
        /** 45 秒无心跳判定断开。 */
        const val DEFAULT_TIMEOUT_MILLIS: Long = 45_000
    }
}
