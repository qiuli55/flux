package top.qiuli55.flux.mobile.core.network.sse

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SseBackoffTest {

    @Test
    fun `退避从 1 秒增长到 15 秒`() {
        assertEquals(1_000L, SseBackoff.delayMillis(1))
        assertEquals(2_000L, SseBackoff.delayMillis(2))
        assertEquals(4_000L, SseBackoff.delayMillis(3))
        assertEquals(8_000L, SseBackoff.delayMillis(4))
        assertEquals(15_000L, SseBackoff.delayMillis(5))
        assertEquals(15_000L, SseBackoff.delayMillis(6))
    }

    @Test
    fun `最多重连六次`() {
        assertTrue(SseBackoff.shouldRetry(6))
        assertFalse(SseBackoff.shouldRetry(7))
        assertNull(SseBackoff.delayMillis(7))
        assertNull(SseBackoff.delayMillis(0))
    }
}
