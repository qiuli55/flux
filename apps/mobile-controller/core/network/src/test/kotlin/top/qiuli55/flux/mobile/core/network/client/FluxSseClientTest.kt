package top.qiuli55.flux.mobile.core.network.client

import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import top.qiuli55.flux.mobile.core.common.FluxError

class FluxSseClientTest {

    private lateinit var server: MockWebServer
    private lateinit var scope: CoroutineScope

    @Before
    fun setUp() {
        server = MockWebServer()
        server.start()
        scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    }

    @After
    fun tearDown() {
        scope.cancel()
        server.shutdown()
    }

    @Test
    fun `HTTP 429 不按致命错误关闭并尊重 Retry-After 重连`() {
        server.enqueue(
            MockResponse()
                .setResponseCode(429)
                .setHeader("Retry-After", "7")
                .setBody("""{"success":false,"code":"rate_limited","message":"too many requests"}"""),
        )

        val reconnectingLatch = CountDownLatch(1)
        val recordedDelay = AtomicReference<Long?>(null)
        val closedReason = AtomicReference<SseCloseReason?>(null)
        val connectionRef = AtomicReference<SseConnection?>(null)

        val client = FluxSseClient(
            callFactory = OkHttpClient(),
            scope = scope,
        )
        val connection = client.openTaskStream(
            baseUrl = server.url("/").toString(),
            taskId = "task-429",
            listener = object : SseListener {
                override fun onReconnecting(attempt: Int, delayMillis: Long, cause: Throwable?) {
                    recordedDelay.set(delayMillis)
                    connectionRef.get()?.close()
                    reconnectingLatch.countDown()
                }

                override fun onClosed(reason: SseCloseReason) {
                    closedReason.set(reason)
                    reconnectingLatch.countDown()
                }
            },
        )
        connectionRef.set(connection)

        assertTrue("应在 429 后触发重连回调", reconnectingLatch.await(5, TimeUnit.SECONDS))
        assertNull("429 不应以 Fatal 关闭", closedReason.get())
        assertEquals(7_000L, recordedDelay.get())
    }

    @Test
    fun `HTTP 408 不按致命错误关闭并触发重连`() {
        // OkHttp 默认会对单个 408 内部自动重试一次，连续返回 408 确保交给 FluxSseClient 处理。
        repeat(2) {
            server.enqueue(
                MockResponse()
                    .setResponseCode(408)
                    .setBody("""{"success":false,"code":"request_timeout","message":"timeout"}"""),
            )
        }

        val reconnectingLatch = CountDownLatch(1)
        val recordedDelay = AtomicReference<Long?>(null)
        val closedReason = AtomicReference<SseCloseReason?>(null)
        val connectionRef = AtomicReference<SseConnection?>(null)

        val client = FluxSseClient(
            callFactory = OkHttpClient(),
            scope = scope,
        )
        val connection = client.openTaskStream(
            baseUrl = server.url("/").toString(),
            taskId = "task-408",
            listener = object : SseListener {
                override fun onReconnecting(attempt: Int, delayMillis: Long, cause: Throwable?) {
                    recordedDelay.set(delayMillis)
                    connectionRef.get()?.close()
                    reconnectingLatch.countDown()
                }

                override fun onClosed(reason: SseCloseReason) {
                    closedReason.set(reason)
                    reconnectingLatch.countDown()
                }
            },
        )
        connectionRef.set(connection)

        assertTrue("应在 408 后触发重连回调", reconnectingLatch.await(5, TimeUnit.SECONDS))
        assertNull("408 不应以 Fatal 关闭", closedReason.get())
        assertEquals(1_000L, recordedDelay.get())
    }

    @Test
    fun `HTTP 404 按致命错误立即关闭`() {
        server.enqueue(
            MockResponse()
                .setResponseCode(404)
                .setBody("""{"success":false,"code":"not_found","message":"missing"}"""),
        )

        val closedLatch = CountDownLatch(1)
        val closedReason = AtomicReference<SseCloseReason?>(null)

        val client = FluxSseClient(
            callFactory = OkHttpClient(),
            scope = scope,
        )
        val connection = client.openTaskStream(
            baseUrl = server.url("/").toString(),
            taskId = "task-404",
            listener = object : SseListener {
                override fun onClosed(reason: SseCloseReason) {
                    closedReason.set(reason)
                    closedLatch.countDown()
                }
            },
        )

        assertTrue("应在 404 后立即关闭", closedLatch.await(5, TimeUnit.SECONDS))
        connection.close()
        val fatal = closedReason.get() as? SseCloseReason.Fatal
        assertNotNull("404 应返回 Fatal", fatal)
        assertTrue(fatal?.error is FluxError.NotFound)
    }
}
