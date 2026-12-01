package top.qiuli55.flux.mobile.core.security

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:security", ModuleInfo.NAME)
    }
}
