package top.qiuli55.flux.mobile.core.common

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:common", ModuleInfo.NAME)
    }
}
