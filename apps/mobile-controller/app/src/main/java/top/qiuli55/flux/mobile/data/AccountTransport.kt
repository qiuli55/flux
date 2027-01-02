package top.qiuli55.flux.mobile.data

import java.io.EOFException
import java.io.IOException
import java.io.InterruptedIOException
import java.net.ProtocolException
import java.net.SocketException
import java.security.cert.CertificateException
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.SSLPeerUnverifiedException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import okhttp3.Call
import okhttp3.EventListener
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import okhttp3.Response
import okhttp3.Request
import okhttp3.RequestBody
import okio.BufferedSink

/**
 * The phone already has a live relay connection while a chat is open. Reuse its TLS connection
 * for account status and permits. Keep credentials out of this shared client: they are set per
 * request, or only on the child FluxApi for that device.
 */
internal object AccountTransport {
    val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .addInterceptor(StartupReadRecovery)
        .build()

    val gateway = client.newBuilder()
        .followRedirects(false)
        .followSslRedirects(false)
        .retryOnConnectionFailure(false)
        .build()
}

// Retry a closed connection once while obtaining headers for a short, read-only screen
// request. Reuse the same call so its cancellation and deadline still apply. No SSE,
// response codes, billing operations or message submissions pass through this retry.
private object StartupReadRecovery : Interceptor {
    private val relayRead = Regex(
        """/api/devices/[^/]+/p/api/v1/(?:health|agents|dsh/status|commerce/catalog|tasks(?:/[^/]+(?:/messages|/runs)?)?)$""",
    )
    private val accountReads = setOf(
        "/api/auth/me", "/api/auth/mail-status", "/api/devices", "/api/me/builtin-models/status",
    )

    override fun intercept(chain: Interceptor.Chain): Response {
        val request = chain.request()
        val path = request.url.encodedPath
        if (request.method != "GET" || (path !in accountReads && !relayRead.matches(path))) {
            return chain.proceed(request)
        }
        return try {
            chain.proceed(request)
        } catch (failure: IOException) {
            if (chain.call().isCanceled() || !failure.isTransientClosure()) throw failure
            chain.proceed(request)
        }
    }

    private fun IOException.isTransientClosure(): Boolean {
        if (this is InterruptedIOException || this is ProtocolException ||
            this is SSLPeerUnverifiedException || this is SSLHandshakeException && cause is CertificateException
        ) return false
        return this is EOFException || this is SocketException || cause is EOFException ||
            message.equals("connection closed", ignoreCase = true)
    }
}

// OkHttp can follow a 503 + Retry-After: 0 even with retryOnConnectionFailure disabled.
// Prevent a second write of a grant request or any message carrying an issued grant.
internal fun RequestBody.oneDelivery(): RequestBody = object : RequestBody() {
    override fun contentType() = this@oneDelivery.contentType()
    override fun contentLength() = this@oneDelivery.contentLength()
    override fun writeTo(sink: BufferedSink) = this@oneDelivery.writeTo(sink)
    override fun isOneShot() = true
}

private class PermitProgress : EventListener() {
    @Volatile var started = false
        private set

    override fun requestHeadersStart(call: Call) {
        started = true
    }
}

/**
 * Only the permit handshake can reconnect, once, before HTTP headers start. A lost response,
 * rejection, task submission, gateway chat, binding or top-up must never be replayed here.
 */
internal suspend fun requestPermit(
    request: Request,
    transport: OkHttpClient = AccountTransport.gateway,
): String {
    require(request.method == "POST" && request.url.encodedPath.endsWith("/api/me/newapi/permit"))
    val permit = request.newBuilder().post(requireNotNull(request.body).oneDelivery()).build()
    repeat(2) { attempt ->
        currentCoroutineContext().ensureActive()
        val progress = PermitProgress()
        val client = transport.newBuilder()
            .callTimeout(15, TimeUnit.SECONDS)
            .eventListener(progress)
            .build()
        try {
            return client.newCall(permit).execute().use { response ->
                if (!response.isSuccessful) throw gatewayRejected(response.code)
                response.body?.string().orEmpty()
            }
        } catch (failure: IOException) {
            currentCoroutineContext().ensureActive()
            val reconnect = attempt == 0 && !progress.started &&
                failure !is SSLPeerUnverifiedException &&
                !(failure is SSLHandshakeException && failure.cause is CertificateException)
            if (!reconnect) throw CloudApiException(
                "permit_unavailable", "内置模型授权连接中断，消息未提交，请检查网络后重试",
            )
        }
    }
    error("Unreachable")
}

internal fun gatewayRejected(status: Int) = CloudApiException(
    "gateway_rejected", "网关请求失败（$status），请检查绑定、额度和模型权限", status,
)
