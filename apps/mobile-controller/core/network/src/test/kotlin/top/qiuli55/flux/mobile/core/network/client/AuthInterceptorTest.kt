package top.qiuli55.flux.mobile.core.network.client

import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import top.qiuli55.flux.mobile.core.common.Clock
import top.qiuli55.flux.mobile.core.common.FixedClock
import top.qiuli55.flux.mobile.core.network.catalog.Source

class AuthInterceptorTest {

    private lateinit var server: MockWebServer
    private val clock = FixedClock(1_000_000L)
    private val json = "application/json; charset=utf-8".toMediaType()

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun newProvider(expiresInMillis: Long = 1_800_000): FakeTokenProvider =
        FakeTokenProvider(
            initial = AuthToken("old-token", clock.nowEpochMillis() + expiresInMillis),
            clock = clock,
        )

    private fun fluxClient(provider: FakeTokenProvider): FluxBackendClient = FluxBackendClient(
        cloudBaseUrl = server.url("/").toString(),
        deviceId = "device-1",
        tokenProvider = provider,
        clock = clock,
        appVersion = "test",
    )

    /** 旧令牌一律 401，新令牌一律 200。 */
    private fun authAwareDispatcher() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse =
                if (request.getHeader("Authorization") == "Bearer old-token") {
                    MockResponse()
                        .setResponseCode(401)
                        .setHeader("Content-Type", "application/json")
                        .setBody("""{"success":false,"code":"unauthenticated","message":"expired"}""")
                } else {
                    MockResponse()
                        .setResponseCode(200)
                        .setHeader("Content-Type", "application/json")
                        .setBody("""{"success":true,"code":"ok","data":{}}""")
                }
        }
    }

    private fun unauthorizedAlways() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse =
                MockResponse()
                    .setResponseCode(401)
                    .setHeader("Content-Type", "application/json")
                    .setBody("""{"success":false,"code":"unauthenticated","message":"expired"}""")
        }
    }

    @Test
    fun `GET 收到 401 后续期并重发一次`() = runBlocking {
        authAwareDispatcher()
        val provider = newProvider()
        val client = fluxClient(provider)

        client.execute(client.request("/api/v1/health").get().build()).use {
            assertEquals(200, it.code)
        }

        assertEquals(1, provider.refreshCount.get())
        assertEquals(2, server.requestCount)
        assertEquals("Bearer old-token", server.takeRequest().getHeader("Authorization"))
        assertEquals("Bearer new-token", server.takeRequest().getHeader("Authorization"))
    }

    @Test
    fun `并发 401 只续期一次`() = runBlocking {
        authAwareDispatcher()
        val provider = newProvider()
        val client = fluxClient(provider)

        val codes = coroutineScope {
            (1..8).map {
                async(Dispatchers.IO) {
                    client.execute(client.request("/api/v1/health").get().build()).use { it.code }
                }
            }.awaitAll()
        }

        assertTrue("全部请求应成功：$codes", codes.all { it == 200 })
        assertEquals(1, provider.refreshCount.get())
        assertTrue(server.requestCount in 9..16)
    }

    @Test
    fun `并发 401 续期失败也只尝试一次`() = runBlocking {
        unauthorizedAlways()
        val provider = FakeTokenProvider(
            initial = AuthToken("old-token", clock.nowEpochMillis() + 1_800_000),
            clock = clock,
            refreshDelayMillis = 100,
            refreshResult = AuthRefreshResult.FAILED,
        )
        val client = fluxClient(provider)

        val codes = coroutineScope {
            (1..8).map {
                async(Dispatchers.IO) {
                    client.execute(client.request("/api/v1/health").get().build()).use { it.code }
                }
            }.awaitAll()
        }

        assertTrue("续期失败后应保持 401：$codes", codes.all { it == 401 })
        assertEquals(1, provider.refreshCount.get())
    }

    @Test
    fun `普通写请求收到 401 不重发`() = runBlocking {
        unauthorizedAlways()
        val provider = newProvider()
        val client = fluxClient(provider)
        val body = "{}".toRequestBody(json)

        client.execute(client.request("/api/v1/tasks/t1/cancel").post(body).build()).use {
            assertEquals(401, it.code)
        }

        assertEquals(1, provider.refreshCount.get())
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `发送消息续期后重发且幂等键不变`() = runBlocking {
        authAwareDispatcher()
        val provider = newProvider()
        val client = fluxClient(provider)
        val clientMessageId = "3fa85f64-5717-4c2f-b3dd-2c963f66afa6"
        val body = """{"content":"你好","client_message_id":"$clientMessageId"}"""
            .toRequestBody(json)

        client.execute(
            client.request("/api/v1/tasks/t1/messages")
                .header("Idempotency-Key", clientMessageId)
                .post(body)
                .build(),
        ).use {
            assertEquals(200, it.code)
        }

        assertEquals(1, provider.refreshCount.get())
        assertEquals(2, server.requestCount)
        val first = server.takeRequest()
        val second = server.takeRequest()
        assertEquals(clientMessageId, first.getHeader("Idempotency-Key"))
        assertEquals(clientMessageId, second.getHeader("Idempotency-Key"))
        assertEquals("Bearer old-token", first.getHeader("Authorization"))
        assertEquals("Bearer new-token", second.getHeader("Authorization"))
    }

    @Test
    fun `缺幂等键时发送消息不重发`() = runBlocking {
        authAwareDispatcher()
        val provider = newProvider()
        val client = fluxClient(provider)
        // 直接挂鉴权拦截器，绕过公共请求头自动补键，模拟调用方漏传幂等键。
        val bare = OkHttpClient.Builder()
            .addInterceptor(
                AuthInterceptor(
                    tokenProvider = provider,
                    clock = clock,
                    endpointMatcher = EndpointMatcher(client.baseUrl, Source.FLUX_BACKEND),
                ),
            )
            .build()
        val body = """{"content":"你好","client_message_id":"3fa85f64-5717-4c2f-b3dd-2c963f66afa6"}"""
            .toRequestBody(json)
        val request = Request.Builder()
            .url("${client.baseUrl}/api/v1/tasks/t1/messages")
            .post(body)
            .build()

        bare.newCall(request).execute().use {
            assertEquals(401, it.code)
        }

        assertEquals(1, provider.refreshCount.get())
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `幂等键与请求体不一致时不重发`() = runBlocking {
        unauthorizedAlways()
        val provider = newProvider()
        val client = fluxClient(provider)
        val body = """{"content":"你好","client_message_id":"3fa85f64-5717-4c2f-b3dd-2c963f66afa6"}"""
            .toRequestBody(json)

        client.execute(
            client.request("/api/v1/tasks/t1/messages")
                .header("Idempotency-Key", "11111111-1111-4111-8111-111111111111")
                .post(body)
                .build(),
        ).use {
            assertEquals(401, it.code)
        }

        assertEquals(1, provider.refreshCount.get())
        assertEquals(1, server.requestCount)
    }

    @Test
    fun `距到期不足 120 秒时提前续期`() = runBlocking {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse =
                MockResponse().setResponseCode(200).setBody("""{"success":true,"data":{}}""")
        }
        val provider = newProvider(expiresInMillis = 60_000)
        val client = fluxClient(provider)

        client.execute(client.request("/api/v1/health").get().build()).use {
            assertEquals(200, it.code)
        }

        assertEquals(1, provider.refreshCount.get())
        assertEquals(1, server.requestCount)
        assertEquals("Bearer new-token", server.takeRequest().getHeader("Authorization"))
    }

    @Test
    fun `令牌提供方返回空或空白时保留调用方自带的 Authorization 请求头`() = runBlocking {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse =
                MockResponse().setResponseCode(200).setBody("""{"success":true,"data":{}}""")
        }
        val nullProvider = FakeTokenProvider(initial = null, clock = clock)
        val clientWithNull = fluxClient(nullProvider)

        clientWithNull.execute(
            clientWithNull.request("/api/v1/health")
                .header("Authorization", "Bearer caller-token")
                .get()
                .build(),
        ).use {
            assertEquals(200, it.code)
        }
        assertEquals("Bearer caller-token", server.takeRequest().getHeader("Authorization"))

        val blankProvider = FakeTokenProvider(
            initial = AuthToken("   ", clock.nowEpochMillis() + 1_800_000),
            clock = clock,
        )
        val clientWithBlank = fluxClient(blankProvider)

        clientWithBlank.execute(
            clientWithBlank.request("/api/v1/health")
                .header("Authorization", "Bearer caller-token-2")
                .get()
                .build(),
        ).use {
            assertEquals(200, it.code)
        }
        assertEquals("Bearer caller-token-2", server.takeRequest().getHeader("Authorization"))
    }

    private class FakeTokenProvider(
        initial: AuthToken?,
        private val clock: Clock,
        private val refreshDelayMillis: Long = 30,
        private val refreshResult: AuthRefreshResult = AuthRefreshResult.REFRESHED,
    ) : AuthTokenProvider {

        @Volatile
        var token: AuthToken? = initial

        val refreshCount = AtomicInteger(0)

        override fun current(): AuthToken? = token

        override suspend fun refresh(): AuthRefreshResult {
            refreshCount.incrementAndGet()
            if (refreshDelayMillis > 0) delay(refreshDelayMillis)
            if (refreshResult == AuthRefreshResult.REFRESHED) {
                token = AuthToken("new-token", clock.nowEpochMillis() + 1_800_000)
            }
            return refreshResult
        }
    }
}
