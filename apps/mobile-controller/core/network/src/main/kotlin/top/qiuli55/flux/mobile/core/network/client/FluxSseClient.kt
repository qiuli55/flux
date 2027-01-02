package top.qiuli55.flux.mobile.core.network.client

import java.io.IOException
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.Call
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.Request
import okhttp3.Response
import top.qiuli55.flux.mobile.core.common.Clock
import top.qiuli55.flux.mobile.core.common.FluxError
import top.qiuli55.flux.mobile.core.common.SystemClock
import top.qiuli55.flux.mobile.core.network.protocol.FluxErrorMapper
import top.qiuli55.flux.mobile.core.network.sse.SseBackoff
import top.qiuli55.flux.mobile.core.network.sse.SseFrame
import top.qiuli55.flux.mobile.core.network.sse.SseFrameParser
import top.qiuli55.flux.mobile.core.network.sse.SseHeartbeatMonitor
import top.qiuli55.flux.mobile.core.network.sse.SseResumeState

/** SSE 关闭原因。 */
sealed interface SseCloseReason {
    /** 调用方主动关闭。 */
    data object ClosedByUser : SseCloseReason

    /** 6 次重连都失败，放弃。 */
    data object RetriesExhausted : SseCloseReason

    /** 不可重试的错误（401、404、409 等）。 */
    data class Fatal(val error: FluxError) : SseCloseReason
}

/** SSE 回调。 */
interface SseListener {
    /** HTTP 200 且开始读流。 */
    fun onOpen() {}

    /** 收到一帧。 */
    fun onFrame(frame: SseFrame) {}

    /** 即将按退避重连。 */
    fun onReconnecting(attempt: Int, delayMillis: Long, cause: Throwable?) {}

    /** 连接结束。 */
    fun onClosed(reason: SseCloseReason) {}
}

/** 可关闭的 SSE 连接。 */
fun interface SseConnection {
    fun close()
}

/** 45 秒没有任何活动，看门狗主动断开。 */
class SseHeartbeatTimeoutException(
    override val message: String = "SSE 45 秒无心跳",
) : IOException(message)

/**
 * 对话事件 SSE 客户端骨架。
 *
 * 真正的连接逻辑保持简单：OkHttp 长连接 + [SseFrameParser] 组帧 +
 * [SseHeartbeatMonitor] 看门狗 + [SseBackoff] 重连；解析、续传、退避均可单测。
 * 调用方应传入 [FluxBackendClient.sseHttpClient] 对应的 [Call.Factory]，
 * 这样 401 由鉴权拦截器统一处理。
 */
class FluxSseClient(
    private val callFactory: Call.Factory,
    private val clock: Clock = SystemClock,
    private val scope: CoroutineScope = CoroutineScope(SupervisorJob() + Dispatchers.IO),
    private val heartbeatTimeoutMillis: Long = SseHeartbeatMonitor.DEFAULT_TIMEOUT_MILLIS,
    private val watchdogIntervalMillis: Long = 5_000,
    private val healthyConnectionMillis: Long = 60_000,
) {

    /** 打开任务事件流；返回的连接可随时关闭。 */
    fun openTaskStream(
        baseUrl: String,
        taskId: String,
        authorization: String? = null,
        resumeState: SseResumeState = SseResumeState(),
        listener: SseListener,
    ): SseConnection {
        val activeCall = AtomicReference<Call?>(null)
        val job = scope.launch {
            runStream(baseUrl, taskId, authorization, resumeState, listener, activeCall)
        }
        return SseConnection {
            job.cancel()
            activeCall.get()?.cancel()
        }
    }

    private suspend fun runStream(
        baseUrl: String,
        taskId: String,
        authorization: String?,
        initialResumeState: SseResumeState,
        listener: SseListener,
        activeCall: AtomicReference<Call?>,
    ) {
        var state = initialResumeState
        var attempt = 0

        while (currentCoroutineContext().isActive) {
            val request = buildRequest(baseUrl, taskId, authorization, state)
            val call = callFactory.newCall(request)
            activeCall.set(call)
            val monitor = SseHeartbeatMonitor(clock.nowEpochMillis(), heartbeatTimeoutMillis)
            val stalled = AtomicBoolean(false)
            var receivedFrame = false
            var lastCause: Throwable? = null
            var retryAfterMillis: Long? = null
            val openedAt = clock.nowEpochMillis()

            val watchdog = scope.launch {
                while (isActive) {
                    delay(watchdogIntervalMillis)
                    if (monitor.isStalled(clock.nowEpochMillis())) {
                        stalled.set(true)
                        call.cancel()
                        return@launch
                    }
                }
            }

            var response: Response? = null
            try {
                response = call.execute()
                if (!response.isSuccessful) {
                    val body = response.body?.string().orEmpty()
                    val retryAfterHeader = response.header("Retry-After")
                    val error = FluxErrorMapper.fromHttp(
                        status = response.code,
                        body = body,
                        retryAfterHeader = retryAfterHeader,
                    )
                    if (response.code in 400..499 && response.code != 408 && response.code != 429) {
                        // 401 已经过鉴权拦截器；到这里说明续期也失败，属于不可重试。
                        // 408（请求超时）与 429（限流）属于可重试状态，需按退避/Retry-After 重连。
                        listener.onClosed(SseCloseReason.Fatal(error))
                        return
                    }
                    retryAfterMillis = (error as? FluxError.RateLimited)
                        ?.retryAfterSeconds
                        ?.times(1_000L)
                        ?: FluxErrorMapper.parseRetryAfterSeconds(retryAfterHeader)?.times(1_000L)
                    throw IOException(error.message)
                }

                listener.onOpen()
                val source = response.body?.source() ?: throw IOException("SSE 响应没有内容")
                val parser = SseFrameParser()
                while (currentCoroutineContext().isActive) {
                    val line = source.readUtf8Line() ?: break
                    monitor.onActivity(clock.nowEpochMillis())
                    val frame = parser.accept(line) ?: continue
                    receivedFrame = true
                    state = state.onFrame(frame)
                    listener.onFrame(frame)
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Throwable) {
                lastCause = if (stalled.get()) SseHeartbeatTimeoutException() else error
            } finally {
                watchdog.cancel()
                response?.close()
                activeCall.compareAndSet(call, null)
            }

            if (!currentCoroutineContext().isActive) return

            // 收到过事件，或连接稳定存活过一段时间，重置退避次数。
            if (receivedFrame || clock.nowEpochMillis() - openedAt >= healthyConnectionMillis) {
                attempt = 0
            }
            attempt++
            val backoffDelayMillis = SseBackoff.delayMillis(attempt)
            if (backoffDelayMillis == null) {
                listener.onClosed(SseCloseReason.RetriesExhausted)
                return
            }
            val delayMillis = maxOf(backoffDelayMillis, retryAfterMillis ?: 0L)
            listener.onReconnecting(attempt, delayMillis, lastCause)
            delay(delayMillis)
        }
    }

    private fun buildRequest(
        baseUrl: String,
        taskId: String,
        authorization: String?,
        state: SseResumeState,
    ): Request {
        val base = baseUrl.toHttpUrlOrNull()
            ?: throw IllegalArgumentException("SSE 基址不合法：$baseUrl")
        val url = base.newBuilder()
            .addPathSegments("api/v1/tasks")
            .addPathSegment(taskId)
            .addPathSegment("stream")
            .addQueryParameter("after_seq", state.queryAfterSeq.toString())
            .build()

        return Request.Builder()
            .url(url)
            .header("Accept", "text/event-stream")
            .apply {
                state.lastEventIdHeader?.let { header("Last-Event-ID", it) }
                authorization?.takeIf { it.isNotBlank() }?.let { header("Authorization", it) }
            }
            .get()
            .build()
    }
}
