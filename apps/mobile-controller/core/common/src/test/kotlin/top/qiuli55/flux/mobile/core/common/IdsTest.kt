package top.qiuli55.flux.mobile.core.common

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class IdsTest {

    private val sampleV4 = "3fa85f64-5717-4c2f-b3dd-2c963f66afa6"

    @Test
    fun `随机生成的值是合法 UUIDv4`() {
        val id = ClientMessageId.random()

        assertTrue(isUuidV4(id.value))
        assertEquals(id, ClientMessageId.parse(id.value))
    }

    @Test
    fun `两次生成不相等`() {
        assertNotEquals(ClientMessageId.random(), ClientMessageId.random())
    }

    @Test
    fun `解析会去除首尾空白`() {
        assertEquals(sampleV4, ClientMessageId.parse("  $sampleV4  ")?.value)
    }

    @Test
    fun `拒绝非 UUIDv4`() {
        assertNull(ClientMessageId.parse("not-a-uuid"))
        assertNull(ClientMessageId.parse(""))
        // UUIDv1：版本位不是 4。
        assertNull(ClientMessageId.parse("2c5ea4c0-4067-11e9-8bad-9b1deb4d3b7d"))
        // 版本位是 4，但变体位是 0。
        assertNull(ClientMessageId.parse("3fa85f64-5717-4c2f-0bdd-2c963f66afa6"))
        assertFalse(isUuidV4("3fa85f64-5717-4c2f-b3dd-2c963f66afa"))
    }

    @Test
    fun `OperationId 使用同一套 UUIDv4 规则`() {
        val id = OperationId.parseOrThrow(sampleV4)

        assertEquals(sampleV4, id.value)
        assertEquals(sampleV4, id.toString())
        assertNull(OperationId.parse(sampleV4.replace("-4c2f-", "-1c2f-")))
    }
}
