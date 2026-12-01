package top.qiuli55.flux.mobile.core.designsystem

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:designsystem", ModuleInfo.NAME)
    }
}
