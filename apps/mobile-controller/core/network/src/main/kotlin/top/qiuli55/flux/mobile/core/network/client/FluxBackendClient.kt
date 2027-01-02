package top.qiuli55.flux.mobile.core.network.client

import java.util.concurrent.TimeUnit
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import top.qiuli55.flux.mobile.core.common.Clock
import top.qiuli55.flux.mobile.core.common.DefaultDispatcherProvider
import top.qiuli55.flux.mobile.core.common.DispatcherProvider
import top.qiuli55.flux.mobile.core.common.SystemClock
import top.qiuli55.flux.mobile.core.network.catalog.Source

/**
 * Flux 后端客户端。
 *
 * 账号模式下基址为 `{cloud}/api/devices/{deviceId}/p`，业务接口路径自带
 * `/api/v1/...`。切换选中设备时用 [withDevice] 重建客户端（基址变化），
 * 底层 OkHttp 连接池与拦截器继续复用。
 */
class FluxBackendClient(
    val cloudBaseUrl: String = DEFAULT_CLOUD_URL,
    val deviceId: String,
    private val tokenProvider: AuthTokenProvider = AuthTokenProvider.None,
    private val appVersion: String = "dev",
    private val clock: Clock = SystemClock,
    private val dispatchers: DispatcherProvider = DefaultDispatcherProvider(),
    private val baseHttpClient: OkHttpClient = OkHttpClient(),
) {

    /** 当前设备的业务基址。 */
    val baseUrl: String = FluxUrls.relayBase(cloudBaseUrl, deviceId)

    private val endpointMatcher = EndpointMatcher(this.baseUrl, Source.FLUX_BACKEND)

    /** 普通请求客户端（含公共请求头与鉴权拦截器）。 */
    internal val httpClient: OkHttpClient = baseHttpClient.newBuilder()
        .connectTimeout(FluxTimeouts.CONNECT_MILLIS, TimeUnit.MILLISECONDS)
        .readTimeout(FluxTimeouts.READ_MILLIS, TimeUnit.MILLISECONDS)
        .writeTimeout(FluxTimeouts.WRITE_MILLIS, TimeUnit.MILLISECONDS)
        .addInterceptor(FluxHeadersInterceptor(appVersion))
        .addInterceptor(
            AuthInterceptor(
                tokenProvider = tokenProvider,
                clock = clock,
                endpointMatcher = endpointMatcher,
                // Flux 后端 /api/v1 全部经过鉴权依赖。
                authPolicy = AuthPolicy.ALWAYS,
            ),
        )
        .build()

    /** 上传附件：读写 180 秒（04 第 7.1 节）。 */
    internal val uploadHttpClient: OkHttpClient = httpClient.newBuilder()
        .readTimeout(FluxTimeouts.UPLOAD_MILLIS, TimeUnit.MILLISECONDS)
        .writeTimeout(FluxTimeouts.UPLOAD_MILLIS, TimeUnit.MILLISECONDS)
        .build()

    /** SSE：不设读取超时，断开由心跳看门狗判定（04 第 6.10 节）。 */
    internal val sseHttpClient: OkHttpClient = httpClient.newBuilder()
        .readTimeout(FluxTimeouts.SSE_READ_MILLIS, TimeUnit.MILLISECONDS)
        .build()

    /** 切换设备：重建基址与客户端。 */
    fun withDevice(deviceId: String): FluxBackendClient = FluxBackendClient(
        cloudBaseUrl = cloudBaseUrl,
        deviceId = deviceId,
        tokenProvider = tokenProvider,
        appVersion = appVersion,
        clock = clock,
        dispatchers = dispatchers,
        baseHttpClient = baseHttpClient,
    )

    /** 拼接业务接口地址。 */
    fun url(path: String): String = FluxUrls.join(baseUrl, path)

    /** 以业务基址创建请求构造器。 */
    fun request(path: String): Request.Builder = Request.Builder().url(url(path))

    /** 在 IO 调度器上执行请求；调用方负责关闭 [Response]。 */
    suspend fun execute(request: Request): Response =
        withContext(dispatchers.io) { httpClient.newCall(request).execute() }
}
