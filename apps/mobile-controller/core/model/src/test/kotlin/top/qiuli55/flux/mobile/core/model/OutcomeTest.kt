package top.qiuli55.flux.mobile.core.model

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test

class OutcomeTest {

    @Test
    fun `Success 取值与 map`() {
        val result: Outcome<Int> = Outcome.Success(2)
        assertEquals(2, result.getOrNull())
        assertEquals(4, result.map { it * 2 }.getOrNull())
    }

    @Test
    fun `Failure 保留原因且 map 不改变失败`() {
        val error = IllegalStateException("boom")
        val result: Outcome<Int> = Outcome.Failure("失败", error)
        assertNull(result.getOrNull())
        val mapped = result.map { it * 2 }
        assertEquals("失败", (mapped as Outcome.Failure).message)
        assertSame(error, mapped.cause)
    }

    @Test
    fun `fold 分派两种结果`() {
        assertEquals("ok:1", Outcome.Success(1).fold({ "ok:$it" }, { "err" }))
        assertEquals("err:no", Outcome.failure<Int>("no").fold({ "ok" }, { "err:${it.message}" }))
    }
}
