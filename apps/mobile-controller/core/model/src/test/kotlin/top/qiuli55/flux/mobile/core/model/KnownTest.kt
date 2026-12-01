package top.qiuli55.flux.mobile.core.model

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test

class KnownTest {

    @Test
    fun `已知值可取值`() {
        val known: Known<RunStatus> = Known.Value(RunStatus.RUNNING)
        assertEquals(RunStatus.RUNNING, known.valueOrNull())
        assertNull(known.unknownRawOrNull())
    }

    @Test
    fun `未知值保留原值且不崩溃`() {
        val known: Known<RunStatus> = Known.Unknown("paused_by_server")
        assertNull(known.valueOrNull())
        assertEquals("paused_by_server", known.unknownRawOrNull())
    }

    @Test
    fun `of 遇到 null 返回 null`() {
        assertNull(Known.of<RunStatus>(null) { RunStatus.valueOf(it) })
    }

    @Test
    fun `of 已知枚举名返回 Value`() {
        val known = Known.of("running") { raw ->
            RunStatus.entries.firstOrNull { it.name.equals(raw, ignoreCase = true) }
        }
        assertSame(RunStatus.RUNNING, known?.valueOrNull())
    }

    @Test
    fun `of 未知枚举名返回 Unknown`() {
        val known = Known.of("paused") { raw ->
            RunStatus.entries.firstOrNull { it.name.equals(raw, ignoreCase = true) }
        }
        assertEquals("paused", known?.unknownRawOrNull())
    }
}
