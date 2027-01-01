package top.qiuli55.flux.mobile.data

import java.io.IOException
import java.net.ProtocolException
import java.net.SocketTimeoutException
import java.security.cert.CertificateException
import java.util.concurrent.atomic.AtomicInteger
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.SSLPeerUnverifiedException
import kotlinx.coroutines.runBlocking
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.Assert.*
import org.junit.Test

class AccountTransportTest {
    private fun MockWebServer.request() = Request.Builder()
        .url(url("/api/me/newapi/permit"))
        .header("Authorization", "Bearer permit-only")
        .post("{}".toRequestBody()).build()

    @Test
    fun relayStatusAndPermitShareConnectionButNotAuthorization() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody("""{"success":true,"data":{"status":"ok"}}"""))
            server.enqueue(MockResponse().setBody("""{"state":"ready","models":[]}"""))
            server.enqueue(MockResponse().setBody("fixture"))
            val relay = FluxApi(ConnectionConfig(server.url("/api/devices/a/p").toString(), "device-only"))
            assertEquals("ok", relay.health().status)
            assertTrue(CloudApi(server.url("/").toString()).builtinModels("account-only").isReady)
            assertEquals("fixture", requestPermit(server.request()))
            val received = List(3) { server.takeRequest() }
            assertEquals(listOf(0, 1, 2), received.map { it.sequenceNumber })
            assertEquals(listOf("Bearer device-only", "Bearer account-only", "Bearer permit-only"),
                received.map { it.getHeader("Authorization") })
            assertEquals(listOf("GET", "GET", "POST"), received.map { it.method })
        }
    }

    @Test
    fun closedConnectionBeforeHeadersReconnectsOnceWithOnePost() = runBlocking {
        MockWebServer().use { server ->
            val attempts = AtomicInteger()
            val client = AccountTransport.gateway.newBuilder().addInterceptor {
                if (attempts.incrementAndGet() == 1) throw IOException("connection closed")
                it.proceed(it.request())
            }.build()
            server.enqueue(MockResponse().setBody("permitted"))
            assertEquals("permitted", requestPermit(server.request(), client))
            assertEquals(2, attempts.get())
            assertEquals(1, server.requestCount)
        }
    }

    @Test
    fun noRetryOnRejectedOrLostResponseOrRedirect() {
        for (code in listOf(401, 403, 409, 429, 503, 307, 0)) {
            MockWebServer().use { server ->
                server.enqueue(when (code) {
                    0 -> MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST)
                    307 -> MockResponse().setResponseCode(code).addHeader("Location", server.url("/other"))
                    503 -> MockResponse().setResponseCode(code).addHeader("Retry-After", "0")
                    else -> MockResponse().setResponseCode(code)
                })
                server.enqueue(MockResponse().setBody("unexpected replay"))
                val failure = assertThrows("HTTP code=$code", CloudApiException::class.java) {
                    runBlocking { requestPermit(server.request()) }
                }
                assertEquals("code=$code", 1, server.requestCount)
                assertEquals(if (code == 0) null else code, failure.httpStatus)
            }
        }
    }

    @Test
    fun noCertificateRetryAndBoundedConnectionErrors() {
        for (invalidPeer in listOf(true, false)) {
            MockWebServer().use { server ->
                val attempts = AtomicInteger()
                val client = AccountTransport.gateway.newBuilder().addInterceptor {
                    attempts.incrementAndGet()
                    if (invalidPeer) throw SSLPeerUnverifiedException("untrusted")
                    throw IOException("connection closed")
                }.build()
                val failure = assertThrows(CloudApiException::class.java) {
                    runBlocking { requestPermit(server.request(), client) }
                }
                assertTrue(failure.message.contains("消息未提交"))
                assertEquals(if (invalidPeer) 1 else 2, attempts.get())
                assertEquals(0, server.requestCount)
            }
        }
    }

    @Test
    fun onlyPermitsMayUseHandshakeRecovery() {
        MockWebServer().use { server ->
            val wrong = server.request().newBuilder().url(server.url("/api/v1/tasks")).build()
            assertThrows(IllegalArgumentException::class.java) { runBlocking { requestPermit(wrong) } }
            assertEquals(0, server.requestCount)
        }
    }

    @Test
    fun transientReadClosureReconnectsOnceForColdStartAndCatalog() {
        MockWebServer().use { server ->
            for (path in listOf(
                "/api/auth/me", "/api/devices", "/api/me/builtin-models/status",
                "/api/auth/mail-status?include_registration=true",
                "/api/devices/a/p/api/v1/tasks", "/api/devices/a/p/api/v1/tasks/id/messages?limit=60",
                "/api/devices/a/p/api/v1/commerce/catalog?runtime=kiro&mode=normal",
            )) {
                val attempts = AtomicInteger()
                val client = AccountTransport.client.newBuilder().addInterceptor {
                    if (attempts.incrementAndGet() == 1) throw IOException("connection closed")
                    it.proceed(it.request())
                }.build()
                server.enqueue(MockResponse().setBody("ready"))
                val request = Request.Builder().url(server.url(path)).build()
                client.newCall(request).execute().use { assertEquals("ready", it.body?.string()) }
                assertEquals(path, 2, attempts.get())
                assertEquals(path, server.takeRequest().path)
            }
        }
    }

    @Test
    fun reconnectExcludesWritesStreamsTimeoutsCancelledCallsAndIdentityFailures() {
        MockWebServer().use { server ->
            val tasks = Request.Builder().url(server.url("/api/devices/a/p/api/v1/tasks")).build()
            fun checkAttempts(request: Request, error: IOException, expected: Int = 1, cancel: Boolean = false) {
                val attempts = AtomicInteger()
                val client = AccountTransport.client.newBuilder().addInterceptor {
                    attempts.incrementAndGet()
                    if (cancel) it.call().cancel()
                    throw error
                }.build()
                assertThrows(IOException::class.java) { client.newCall(request).execute() }
                assertEquals(request.url.encodedPath, expected, attempts.get())
            }
            checkAttempts(tasks, IOException("connection closed"), 2)
            checkAttempts(tasks, IOException("connection closed"), cancel = true)
            checkAttempts(tasks, SSLPeerUnverifiedException("identity"))
            checkAttempts(tasks, SSLHandshakeException("TLS").apply { initCause(CertificateException()) })
            checkAttempts(tasks, SocketTimeoutException("timeout"))
            checkAttempts(tasks, ProtocolException("bad header"))
            checkAttempts(tasks.newBuilder().post("content".toRequestBody()).build(), IOException())
            checkAttempts(tasks.newBuilder().url(server.url("/api/devices/a/p/api/v1/tasks/id/stream")).build(), IOException())
            checkAttempts(tasks.newBuilder().url(server.url("/api/me/newapi/chat")).build(), IOException())
            assertEquals(0, server.requestCount)
        }
    }

    @Test
    fun taskListRecoversFromDroppedHeadersButReturnsAnHttpRejection() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST))
            server.enqueue(MockResponse().setBody("""{"success":true,"data":[]}"""))
            server.enqueue(MockResponse().setResponseCode(403))
            server.enqueue(MockResponse().setBody("unexpected retry"))
            val relay = FluxApi(ConnectionConfig(server.url("/api/devices/a/p").toString(), "device-only"))
            assertTrue(relay.listTasks().isEmpty())
            assertEquals(2, server.requestCount)
            val error = runCatching { relay.listTasks() }.exceptionOrNull()
            assertTrue(error is FluxApiException)
            assertEquals(3, server.requestCount)
            repeat(3) {
                val request = server.takeRequest()
                assertEquals("GET", request.method)
                assertEquals("/api/devices/a/p/api/v1/tasks", request.path)
            }
        }
    }
}
