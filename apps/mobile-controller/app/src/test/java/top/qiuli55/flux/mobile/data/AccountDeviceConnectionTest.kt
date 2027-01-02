package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AccountDeviceConnectionTest {
    @Test
    fun `same cloud origin serves device discovery and routes to selected backend`() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(
                jsonResponse("""[{"device_id":"server-a","name":"A机","platform":"server","status":"online"}]"""),
            )
            server.enqueue(
                jsonResponse("""{"success":true,"data":{"status":"ok","app":"Flux","env":"production"}}"""),
            )

            val cloudUrl = server.url("/").toString()
            val session = AccountSession(cloudUrl = cloudUrl, accessToken = "test-access")
            val device = CloudApi(cloudUrl).devices(session.accessToken).single()
            assertTrue(device.isOnline)
            val selected = session.copy(deviceId = device.deviceId, deviceName = device.name)
            val config = ConnectionConfig(selected.proxyBaseUrl, selected.accessToken)
            assertTrue(config.isRelay)
            assertEquals("ok", FluxApi(config).health().status)

            val listing = server.takeRequest()
            assertEquals("/api/devices", listing.path)
            assertEquals("Bearer test-access", listing.getHeader("Authorization"))
            val health = server.takeRequest()
            assertEquals("/api/devices/server-a/p/api/v1/health", health.path)
            assertEquals("Bearer test-access", health.getHeader("Authorization"))
        }
    }

    private fun jsonResponse(body: String) = MockResponse()
        .setHeader("Content-Type", "application/json")
        .setBody(body)
}
