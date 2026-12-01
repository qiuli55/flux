package top.qiuli55.flux.mobile.core.datastore

import org.junit.Assert.assertEquals
import org.junit.Test

class ModuleInfoTest {
    @Test
    fun moduleNameIsStable() {
        assertEquals("core:datastore", ModuleInfo.NAME)
    }
}
