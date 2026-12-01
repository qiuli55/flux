package top.qiuli55.flux.mobile.core.config

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:config", ModuleInfo.NAME)
    }
}
