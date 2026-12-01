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

/**
 * 账号服务客户端（`{cloud}/api/...`）。
 *
 * 账号服务是独立服务，不改代码；本类只负责基址、超时、公共请求头与执行。
 * 令牌续期拦截器在 FE-03 的鉴权部分接入。
 */
class AccountServiceClient(
    baseUrl: String = DEFAULT_CLOUD_URL,
    @Suppress("unused") private val tokenProvider: AuthTokenProvider = AuthTokenProvider.None,
    appVersion: String = "dev",
    @Suppress("unused") private val clock: Clock = SystemClock,
    private val dispatchers: DispatcherProvider = DefaultDispatcherProvider(),
    baseHttpClient: OkHttpClient = OkHttpClient(),
) {

    /** 规范化后的账号云地址。 */
    val baseUrl: String = FluxUrls.normalizeCloudUrl(baseUrl)

    /** 已装配公共请求头的 OkHttp 客户端；测试可直接用 raw 请求验证。 */
    internal val httpClient: OkHttpClient = baseHttpClient.newBuilder()
        .connectTimeout(FluxTimeouts.CONNECT_MILLIS, TimeUnit.MILLISECONDS)
        .readTimeout(FluxTimeouts.READ_MILLIS, TimeUnit.MILLISECONDS)
        .writeTimeout(FluxTimeouts.WRITE_MILLIS, TimeUnit.MILLISECONDS)
        .addInterceptor(FluxHeadersInterceptor(appVersion))
        .build()

    /** 拼接账号服务地址。 */
    fun url(path: String): String = FluxUrls.join(baseUrl, path)

    /** 以账号服务基址创建请求构造器。 */
    fun request(path: String): Request.Builder = Request.Builder().url(url(path))

    /** 在 IO 调度器上执行请求；调用方负责关闭 [Response]。 */
    suspend fun execute(request: Request): Response =
        withContext(dispatchers.io) { httpClient.newCall(request).execute() }
}
