package top.qiuli55.flux.mobile.core.network.client

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotSame
import org.junit.Test

class FluxBackendClientTest {

    @Test
    fun `基址为账号云中转并带设备 id`() {
        val client = FluxBackendClient(
            cloudBaseUrl = "https://flux.example.com/",
            deviceId = "dev-1",
        )

        assertEquals("https://flux.example.com/api/devices/dev-1/p", client.baseUrl)
        assertEquals(
            "https://flux.example.com/api/devices/dev-1/p/api/v1/tasks",
            client.url("/api/v1/tasks"),
        )
    }

    @Test
    fun `切换设备重建客户端与基址`() {
        val first = FluxBackendClient(
            cloudBaseUrl = "https://flux.example.com",
            deviceId = "dev-1",
        )

        val second = first.withDevice("dev-2")

        assertEquals("https://flux.example.com/api/devices/dev-2/p", second.baseUrl)
        assertNotSame(first.httpClient, second.httpClient)
    }

    @Test
    fun `超时符合 04 第 1_2 节`() {
        val client = FluxBackendClient(
            cloudBaseUrl = "https://flux.example.com",
            deviceId = "dev-1",
        )

        assertEquals(15_000, client.httpClient.connectTimeoutMillis)
        assertEquals(120_000, client.httpClient.readTimeoutMillis)
        assertEquals(30_000, client.httpClient.writeTimeoutMillis)

        assertEquals(180_000, client.uploadHttpClient.readTimeoutMillis)
        assertEquals(180_000, client.uploadHttpClient.writeTimeoutMillis)

        assertEquals(0, client.sseHttpClient.readTimeoutMillis)
    }
}
