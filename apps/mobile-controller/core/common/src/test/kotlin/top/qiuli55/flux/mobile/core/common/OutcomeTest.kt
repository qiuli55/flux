package top.qiuli55.flux.mobile.core.common

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class OutcomeTest {

    @Test
    fun `成功携带值并可映射`() {
        val result = successOf(2).map { it * 3 }

        assertTrue(result.isSuccess)
        assertEquals(6, result.getOrNull())
        assertNull(result.errorOrNull())
    }

    @Test
    fun `失败原样穿过 map 并保留错误`() {
        val error = FluxError.NotFound()
        val result = failureOf<Int>(error).map { it * 3 }

        assertTrue(result.isFailure)
        assertEquals(error, result.errorOrNull())
        assertEquals(7, result.getOrElse { 7 })
    }

    @Test
    fun `getOrThrow 在失败时抛出包装异常`() {
        val error = FluxError.Conflict()

        val thrown = runCatching { failureOf<Unit>(error).getOrThrow() }.exceptionOrNull()

        assertTrue(thrown is FluxException)
        assertEquals(error, (thrown as FluxException).error)
    }

    @Test
    fun `onSuccess 与 onFailure 只触发对应分支`() {
        var successes = 0
        var failures = 0

        successOf("ok").onSuccess { successes++ }.onFailure { failures++ }
        failureOf<String>(FluxError.Network()).onSuccess { successes++ }.onFailure { failures++ }

        assertEquals(1, successes)
        assertEquals(1, failures)
        assertFalse(successOf(1).isFailure)
    }
}
