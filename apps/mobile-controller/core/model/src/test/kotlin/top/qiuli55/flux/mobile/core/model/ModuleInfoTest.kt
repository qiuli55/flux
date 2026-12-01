package top.qiuli55.flux.mobile.core.model

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:model", ModuleInfo.NAME)
    }
}
