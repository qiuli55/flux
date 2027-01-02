package top.qiuli55.flux.mobile.core.common

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class ClockTest {

    @Test
    fun `固定时钟可推进与设置`() {
        val clock = FixedClock(1_000)

        assertEquals(1_000, clock.nowEpochMillis())
        assertEquals(Instant.ofEpochMilli(1_000), clock.now())

        clock.advanceBy(500)
        assertEquals(1_500, clock.nowEpochMillis())

        clock.set(9_000)
        assertEquals(9_000, clock.nowEpochMillis())
    }
}
