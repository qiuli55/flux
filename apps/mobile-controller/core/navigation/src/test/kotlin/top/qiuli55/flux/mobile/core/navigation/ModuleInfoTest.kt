package top.qiuli55.flux.mobile.core.navigation

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:navigation", ModuleInfo.NAME)
    }
}
