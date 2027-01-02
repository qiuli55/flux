package top.qiuli55.flux.mobile.ui.v2

import java.io.IOException
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.sync.Mutex
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Test
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.AccountSessionExpired
import top.qiuli55.flux.mobile.data.AccountSessions
import top.qiuli55.flux.mobile.data.CloudApi
import top.qiuli55.flux.mobile.data.CloudApiException
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxApiException

class SessionRecoveryTest {
    private val saved = AccountSession(
        accessToken = "previous",
        refreshToken = "refresh-previous",
        username = "mobile-test",
        deviceId = "device-a",
        deviceName = "Test Device",
    )
    private val next = saved.copy(accessToken = "renewed", refreshToken = "refresh-renewed")

    @Test
    fun `account security retries a rejected bearer with a renewed session`() = runBlocking {
        MockWebServer().use { server ->
            val base = server.url("/").toString().trimEnd('/')
            server.enqueue(unauthorized())
            server.enqueue(json(200, """{"access_token":"renewed","refresh_token":"refresh-renewed","expires_in":1800}"""))
            val expectedUrl = "$base/api/auth/web-session/enter?code=test"
            server.enqueue(json(200, """{"url":"$expectedUrl","expires_in":60}"""))
            val cache = Cache(saved.copy(cloudUrl = base))
            val cloud = CloudApi(base)
            val sessions = cache.manager { cloud.refresh(it.refreshToken) }

            assertEquals(expectedUrl, sessions.authorized { cloud.webSession(it.accessToken) })
            assertEquals("Bearer previous", server.takeRequest().getHeader("Authorization"))
            val refresh = server.takeRequest()
            assertEquals("/api/auth/token", refresh.path)
            assertEquals("""{"refresh_token":"refresh-previous"}""", refresh.body.readUtf8())
            assertEquals("Bearer renewed", server.takeRequest().getHeader("Authorization"))
            assertEquals(saved.deviceId, cache.session?.deviceId)
            assertEquals(saved.username, cache.session?.username)
            assertEquals(next.refreshToken, cache.session?.refreshToken)
        }
    }

    @Test
    fun `concurrent rejections yield one refresh and one saved session`() = runBlocking {
        val cache = Cache(saved)
        val sessions = cache.manager { next }

        val recovered = List(3) { async { sessions.current(rejectedToken = saved.accessToken) } }.awaitAll()

        assertEquals(listOf(next, next, next), recovered)
        assertEquals(1, cache.writes)
    }

    @Test
    fun `an early refresh network error retains the session and a rejected read surfaces it`() {
        val failure = IOException("test network down")
        val soonToExpire = saved.copy(expiresAtEpochSec = System.currentTimeMillis() / 1_000 + 10)
        val cache = Cache(soonToExpire)
        val sessions = cache.manager { throw failure }

        assertEquals(soonToExpire, runBlocking { sessions.current() })
        val error = assertThrows(IOException::class.java) {
            runBlocking { sessions.current(rejectedToken = saved.accessToken) }
        }
        assertSame(failure, error)
        assertEquals(soonToExpire, cache.session)
    }

    @Test
    fun `a rejected access token and rejected refresh clear the session`() {
        val cache = Cache(saved)
        val rejected = CloudApiException("unauthenticated", "expired", 401)
        val sessions = cache.manager(checkAccess = { throw rejected }) { throw rejected }
        assertThrows(AccountSessionExpired::class.java) {
            runBlocking { sessions.current(rejectedToken = saved.accessToken) }
        }
        assertNull(cache.session)
        assertEquals(0, cache.writes)
    }

    @Test
    fun `a rejected device request does not clear a valid cloud account`() = runBlocking {
        val rejected = CloudApiException("unauthenticated", "expired", 401)
        val cache = Cache(saved)
        var checked = false
        val sessions = cache.manager(checkAccess = { checked = true }) { throw rejected }

        assertEquals(saved, sessions.current(rejectedToken = saved.accessToken))

        assertEquals(saved, cache.session)
        assertEquals(true, checked)
    }

    @Test
    fun `relay read carries the new bearer and a write is never replayed`() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(unauthorized())
            server.enqueue(json(200, """{"success":true,"data":[]}"""))
            server.enqueue(unauthorized())
            val config = ConnectionConfig(server.url("/api/devices/device-a/p").toString(), "previous")
            var refreshes = 0
            val api = FluxApi(config) {
                refreshes++
                "renewed"
            }

            assertEquals(emptyList<Any>(), api.listTasks())
            assertEquals("Bearer previous", server.takeRequest().getHeader("Authorization"))
            assertEquals("Bearer renewed", server.takeRequest().getHeader("Authorization"))
            val failure = assertThrows(FluxApiException::class.java) {
                runBlocking { api.deleteTask("task-a") }
            }
            assertEquals("unauthenticated", failure.code)
            assertEquals("DELETE", server.takeRequest().method)
            assertEquals(1, refreshes)
            assertEquals(3, server.requestCount)
        }
    }

    @Test
    fun `a device rejecting the refreshed bearer reports device authorization`() {
        MockWebServer().use { server ->
            server.enqueue(unauthorized())
            server.enqueue(unauthorized())
            val config = ConnectionConfig(server.url("/api/devices/device-a/p").toString(), "previous")
            val api = FluxApi(config) { "renewed" }

            val failure = assertThrows(FluxApiException::class.java) { runBlocking { api.listTasks() } }

            assertEquals("device_auth_rejected", failure.code)
            assertFalse(failure.message.contains("重新登录"))
            assertEquals(2, server.requestCount)
        }
    }

    private class Cache(var session: AccountSession?) {
        var writes = 0

        fun manager(
            checkAccess: suspend (AccountSession) -> Unit = {},
            refresh: suspend (AccountSession) -> AccountSession,
        ) = AccountSessions(
            mutex = Mutex(),
            read = { session },
            save = { previous, updated ->
                check(previous == session)
                session = updated
                writes++
                true
            },
            expire = { session = null },
            refresh = refresh,
            checkAccess = checkAccess,
        )
    }

    private fun unauthorized() = json(401, """{"detail":"未登录或登录已过期"}""")

    private fun json(code: Int, body: String) =
        MockResponse().setResponseCode(code).setHeader("Content-Type", "application/json").setBody(body)
}
