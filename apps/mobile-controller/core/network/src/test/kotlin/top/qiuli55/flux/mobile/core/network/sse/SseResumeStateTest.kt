package top.qiuli55.flux.mobile.core.network.sse

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SseResumeStateTest {

    @Test
    fun `after_seq 与 Last_event_ID 取较大值`() {
        assertEquals(12L, SseResumeState.from("12", 5).queryAfterSeq)
        assertEquals(20L, SseResumeState.from("9", 20).queryAfterSeq)
        assertEquals(0L, SseResumeState.from(null, 0).queryAfterSeq)
    }

    @Test
    fun `数字 id 推进 after_seq`() {
        val state = SseResumeState(afterSeq = 10).onFrame(SseFrame(id = "13"))

        assertEquals(13L, state.queryAfterSeq)
        assertEquals("13", state.lastEventIdHeader)
    }

    @Test
    fun `较小的数字 id 不回退 after_seq`() {
        val state = SseResumeState(afterSeq = 10, lastEventId = "13").onFrame(SseFrame(id = "9"))

        assertEquals(10L, state.queryAfterSeq)
        assertEquals("9", state.lastEventIdHeader)
    }

    @Test
    fun `非数字 id 只更新 header`() {
        val state = SseResumeState(afterSeq = 10).onFrame(SseFrame(id = "evt-a"))

        assertEquals(10L, state.queryAfterSeq)
        assertEquals("evt-a", state.lastEventIdHeader)
    }

    @Test
    fun `缺省 id 保持原状态`() {
        val original = SseResumeState(afterSeq = 10, lastEventId = "13")

        assertEquals(original, original.onFrame(SseFrame(id = null)))
    }

    @Test
    fun `空 id 重置 Last_event_ID`() {
        val state = SseResumeState(afterSeq = 10, lastEventId = "13").onFrame(SseFrame(id = ""))

        assertEquals(10L, state.queryAfterSeq)
        assertNull(state.lastEventIdHeader)
        assertNull(state.lastEventId)
    }
}
