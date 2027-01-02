package top.qiuli55.flux.mobile.core.common

import java.time.Instant

/**
 * 时间来源。
 *
 * 令牌续期、SSE 心跳判定、缓存过期都走这个接口，测试里注入固定时钟，
 * 不在业务代码里直接读 `System.currentTimeMillis()`。
 */
interface Clock {
    /** 当前 Unix 毫秒时间戳。 */
    fun nowEpochMillis(): Long

    /** 当前时刻。 */
    fun now(): Instant = Instant.ofEpochMilli(nowEpochMillis())
}

/** 生产环境时钟。 */
object SystemClock : Clock {
    override fun nowEpochMillis(): Long = System.currentTimeMillis()
}

/** 固定时钟，供测试或纯函数调用。 */
class FixedClock(private var epochMillis: Long) : Clock {

    override fun nowEpochMillis(): Long = epochMillis

    /** 推进时间（毫秒）。 */
    fun advanceBy(millis: Long) {
        epochMillis += millis
    }

    /** 设置时间（毫秒）。 */
    fun set(epochMillis: Long) {
        this.epochMillis = epochMillis
    }
}
