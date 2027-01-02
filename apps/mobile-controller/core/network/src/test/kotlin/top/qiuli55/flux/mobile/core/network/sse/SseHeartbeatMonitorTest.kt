package top.qiuli55.flux.mobile.core.network.sse

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SseHeartbeatMonitorTest {

    @Test
    fun `45 秒无活动判定断开`() {
        val monitor = SseHeartbeatMonitor(lastActivityMillis = 1_000)

        assertFalse(monitor.isStalled(1_000 + 44_999))
        assertTrue(monitor.isStalled(1_000 + 45_000))
    }

    @Test
    fun `收到心跳后重新计时`() {
        val monitor = SseHeartbeatMonitor(lastActivityMillis = 1_000)
        monitor.onActivity(40_000)

        assertFalse(monitor.isStalled(80_000))
        assertTrue(monitor.isStalled(85_000))
    }

    @Test
    fun `剩余时间不小于零`() {
        val monitor = SseHeartbeatMonitor(lastActivityMillis = 1_000)

        assertEquals(45_000L, monitor.millisUntilTimeout(1_000))
        assertEquals(5_000L, monitor.millisUntilTimeout(41_000))
        assertEquals(0L, monitor.millisUntilTimeout(50_000))
    }
}
