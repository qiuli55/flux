package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AccountDeviceConnectionTest {
    @Test fun desktopGuidanceMatchesElectronPlatformsAndNeverTellsAServerToOpenSettings() {
        val win = DeviceInfo(platform = "win32", version = "desktop")
        assertEquals("Windows", win.platformLabel)
        assertEquals("macOS", win.copy(platform = "darwin").platformLabel)
        assertTrue(win.connectionHint.contains("允许手机访问"))
        assertTrue(win.copy(platform = "linux").connectionHint.contains("允许手机访问"))
        assertTrue(DeviceInfo.DESKTOP_SETUP.contains("订阅与账号"))
        assertTrue(DeviceInfo(platform = "server").connectionHint.contains("服务"))
        assertEquals("在线", win.copy(status = "online").connectionHint)
    }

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
