package top.qiuli55.flux.mobile.core.platform

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:platform", ModuleInfo.NAME)
    }
}
