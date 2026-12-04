package top.qiuli55.flux.mobile.core.testing

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:testing", ModuleInfo.NAME)
    }
}
