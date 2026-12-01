package top.qiuli55.flux.mobile.core.database

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:database", ModuleInfo.NAME)
    }
}
