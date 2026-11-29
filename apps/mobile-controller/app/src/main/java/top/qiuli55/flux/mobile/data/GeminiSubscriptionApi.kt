package top.qiuli55.flux.mobile.data

import android.net.Uri
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.serializer
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/**
 * Gemini 订阅 API（企业 Google Cloud OAuth）。
 *
 * 独立成类是为了避免碰 FluxApi 的私有请求实现（它是高冲突文件）：沿用同一套
 * ConnectionConfig / OkHttp / 错误文案口径即可，个人 API Key 仍然走现有密钥库。
 */
class GeminiSubscriptionApi(private val config: ConnectionConfig) {
    private val json = Json {
        ignoreUnknownKeys = true
        explicitNulls = false
        isLenient = true
    }

    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .addInterceptor { chain ->
            val request = chain.request().newBuilder().apply {
                if (config.token.isNotBlank()) {
                    header("Authorization", "Bearer ${config.token.trim()}")
                }
                header("Accept", "application/json")
            }.build()
            chain.proceed(request)
        }
        .build()

    suspend fun status(): GeminiAccountStatus = get("api/v1/gemini")

    /** 只启动企业 Google Cloud OAuth；个人用户不应调用（个人走密钥库 API Key）。 */
    suspend fun startLogin(): GeminiLoginSession =
        post("api/v1/gemini/login", buildJsonObject {})

    suspend fun loginState(loginId: String): GeminiLoginSession =
        get("api/v1/gemini/login/${Uri.encode(loginId)}")

    /** 保存 Google Cloud 项目与 location；保存后企业通道才就绪。 */
    suspend fun saveProject(projectId: String, location: String): GeminiAccountStatus =
        post(
            "api/v1/gemini/project",
            buildJsonObject {
                put("project_id", projectId.trim())
                put("location", location.trim())
            },
        )

    suspend fun logout(): GeminiLogoutResult =
        post("api/v1/gemini/logout", buildJsonObject {})

    // ------------------------------------------------------------ 请求

    private suspend inline fun <reified T> get(path: String): T = request("GET", path, null)

    private suspend inline fun <reified T> post(path: String, body: JsonObject): T =
        request("POST", path, body)

    private suspend inline fun <reified T> request(
        method: String,
        path: String,
        body: JsonObject?,
    ): T = withContext(Dispatchers.IO) {
        val requestBody = body?.toString()?.toRequestBody(JSON)
        val request = Request.Builder().url(url(path)).method(method, requestBody).build()
        val response = try {
            client.newCall(request).execute()
        } catch (e: Exception) {
            val detail = e.message?.takeIf { it.isNotBlank() } ?: e::class.simpleName ?: "网络请求失败"
            throw FluxApiException("network_error", "网络请求失败（$detail）")
        }
        response.use {
            val text = it.body?.string().orEmpty()
            if (!it.isSuccessful) {
                val info = parseApiError(text, it.code)
                throw FluxApiException(info.code, info.message)
            }
            if (text.isBlank()) throw FluxApiException("empty_response", "服务端返回为空")
            val envelope = runCatching {
                json.decodeFromString<Envelope<JsonElement>>(text)
            }.getOrElse {
                throw FluxApiException(
                    "invalid_response",
                    "服务端返回格式无法识别：${it.message ?: "未知格式"}",
                )
            }
            if (!envelope.success) {
                throw FluxApiException(
                    envelope.code.ifBlank { "api_error" },
                    envelope.message.ifBlank { fallbackApiMessage(it.code) },
                )
            }
            val data = envelope.data ?: throw FluxApiException("empty_data", "服务端响应缺少 data")
            json.decodeFromJsonElement(serializer<T>(), data)
        }
    }

    private fun url(path: String): String =
        config.baseUrl.trimEnd('/') + "/" + path.trimStart('/')

    private companion object {
        private val JSON = "application/json; charset=utf-8".toMediaType()
    }
}
