package top.qiuli55.flux.mobile.core.network.client

import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import top.qiuli55.flux.mobile.core.common.isUuidV4

class FluxHeadersInterceptorTest {

    private lateinit var server: MockWebServer

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun client(): AccountServiceClient = AccountServiceClient(
        baseUrl = server.url("/").toString(),
        appVersion = "1.2.3",
    )

    @Test
    fun `GET 带公共请求头且不带幂等键`() = runBlocking {
        server.enqueue(MockResponse().setBody("{}"))
        val client = client()

        client.execute(client.request("/api/auth/mail-status").get().build()).close()

        val recorded = server.takeRequest()
        assertEquals("application/json", recorded.getHeader("Accept"))
        assertTrue(isUuidV4(recorded.getHeader("X-Request-Id")!!))
        assertEquals("android/1.2.3", recorded.getHeader("X-Flux-Client"))
        assertNull(recorded.getHeader("Idempotency-Key"))
    }

    @Test
    fun `写请求自动补幂等键`() = runBlocking {
        server.enqueue(MockResponse().setBody("{}"))
        val client = client()
        val body = "{}".toRequestBody("application/json; charset=utf-8".toMediaType())

        client.execute(client.request("/api/auth/login/token").post(body).build()).close()

        val recorded = server.takeRequest()
        assertEquals("POST", recorded.method)
        assertTrue(isUuidV4(recorded.getHeader("Idempotency-Key")!!))
    }

    @Test
    fun `调用方显式传入的幂等键保持不变`() = runBlocking {
        server.enqueue(MockResponse().setBody("{}"))
        val client = client()
        val key = "3fa85f64-5717-4c2f-b3dd-2c963f66afa6"
        val body = "{}".toRequestBody("application/json; charset=utf-8".toMediaType())

        client.execute(
            client.request("/api/v1/tasks/t1/messages")
                .header("Idempotency-Key", key)
                .post(body)
                .build(),
        ).close()

        assertEquals(key, server.takeRequest().getHeader("Idempotency-Key"))
    }

    @Test
    fun `DELETE 没有请求体也补幂等键`() = runBlocking {
        server.enqueue(MockResponse().setBody("{}"))
        val client = client()

        client.execute(client.request("/api/auth/logout").delete().build()).close()

        assertTrue(isUuidV4(server.takeRequest().getHeader("Idempotency-Key")!!))
    }

    @Test
    fun `SSE 的 Accept 不被覆盖`() = runBlocking {
        server.enqueue(MockResponse().setBody("event: x\ndata: {}\n\n"))
        val client = client()

        client.execute(
            client.request("/api/v1/tasks/t1/stream")
                .header("Accept", "text/event-stream")
                .get()
                .build(),
        ).close()

        assertEquals("text/event-stream", server.takeRequest().getHeader("Accept"))
    }
}
