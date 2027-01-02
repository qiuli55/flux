package top.qiuli55.flux.mobile.core.network.client

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FluxUrlsTest {

    @Test
    fun `账号云地址规范化`() {
        assertEquals("https://flux.example.com", FluxUrls.normalizeCloudUrl(" flux.example.com/ "))
        assertEquals("https://flux.example.com", FluxUrls.normalizeCloudUrl("https://flux.example.com/"))
        assertEquals("http://127.0.0.1:8080", FluxUrls.normalizeCloudUrl("http://127.0.0.1:8080/"))
    }

    @Test(expected = IllegalArgumentException::class)
    fun `拒绝带查询参数的账号云地址`() {
        FluxUrls.normalizeCloudUrl("https://flux.example.com?x=1")
    }

    @Test
    fun `中转基址与业务地址`() {
        val base = FluxUrls.relayBase("https://flux.example.com/", "device-1")

        assertEquals("https://flux.example.com/api/devices/device-1/p", base)
        assertEquals("$base/api/v1/tasks", FluxUrls.join(base, "/api/v1/tasks"))
        assertTrue(FluxUrls.isRelay(base))
        assertTrue(FluxUrls.isRelay("$base/api/v1/tasks"))
        assertFalse(FluxUrls.isRelay("https://flux.example.com"))
        assertFalse(FluxUrls.isRelay("https://flux.example.com/api/devices/device-1"))
        assertFalse(FluxUrls.isRelay("https://flux.example.com/api/devices/device-1/pfoo"))
    }

    @Test(expected = IllegalArgumentException::class)
    fun `deviceId 不能为空`() {
        FluxUrls.relayBase("https://flux.example.com", "  ")
    }

    @Test(expected = IllegalArgumentException::class)
    fun `deviceId 不能包含斜杠`() {
        FluxUrls.relayBase("https://flux.example.com", "a/b")
    }
}
