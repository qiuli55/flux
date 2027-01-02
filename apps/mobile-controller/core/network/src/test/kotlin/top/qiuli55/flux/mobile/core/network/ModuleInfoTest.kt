package top.qiuli55.flux.mobile.core.network

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:network", ModuleInfo.NAME)
    }
}
