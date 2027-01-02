package top.qiuli55.flux.mobile.data

import java.net.URI
import java.net.URLEncoder
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/**
 * 账号云（B 机）的会话与设备模型。
 *
 * 与「服务器地址 + 令牌」的手动连接并存：账号模式下 baseUrl 指向云端中转
 * `/api/devices/{device_id}/p`，token 用账号云的 access token，后端本地验签。
 */
@Serializable
data class AccountSession(
    val cloudUrl: String = DEFAULT_CLOUD_URL,
    val accessToken: String = "",
    val refreshToken: String = "",
    val username: String = "",
    val displayName: String = "",
    val email: String = "",
    val expiresAtEpochSec: Long = 0,
    val deviceId: String = "",
    val deviceName: String = "",
) {
    val isSignedIn: Boolean get() = accessToken.isNotBlank()
    val hasDevice: Boolean get() = deviceId.isNotBlank()

    /** 提前 2 分钟续期，避免刚进页面就被判过期。 */
    val isExpiringSoon: Boolean
        get() = expiresAtEpochSec > 0 &&
            expiresAtEpochSec - System.currentTimeMillis() / 1000 < 120

    /** 账号模式下 Flux 的基址：云端中转入口。 */
    val proxyBaseUrl: String
        get() = cloudUrl.trimEnd('/').toHttpUrl().newBuilder()
            .addPathSegments("api/devices")
            .addPathSegment(deviceId)
            .addPathSegment("p")
            .build()
            .toString()

    companion object {
        const val DEFAULT_CLOUD_URL = "https://flux.qiuli55.top"
    }
}

@Serializable
data class CloudUser(
    val id: Int = 0,
    val email: String? = null,
    val username: String = "",
    @SerialName("display_name") val displayName: String? = null,
)

@Serializable
data class CloudTokenResponse(
    @SerialName("access_token") val accessToken: String = "",
    @SerialName("refresh_token") val refreshToken: String = "",
    @SerialName("expires_in") val expiresIn: Int = 0,
    val user: CloudUser = CloudUser(),
)

@Serializable
data class MailStatus(
    @SerialName("enabled") val enabled: Boolean,
    // 旧版账号云只返回 enabled，维持旧版注册入口。
    @SerialName("registration_enabled") val registrationEnabled: Boolean = true,
)

@Serializable
data class WebSessionResponse(
    val url: String = "",
    @SerialName("expires_in") val expiresIn: Int = 0,
)

@Serializable
data class DeviceInfo(
    @SerialName("device_id") val deviceId: String = "",
    val name: String = "",
    val platform: String = "",
    val version: String? = null,
    val status: String = "offline",
    @SerialName("last_seen_at") val lastSeenAt: String? = null,
) {
    val isOnline: Boolean get() = status == "online"
    val connectionHint: String
        get() = when {
            isOnline -> "在线"
            version == "desktop" || platform in setOf("win32", "windows", "darwin", "macos") ->
                "离线，请在电脑的「订阅与账号」中允许手机访问"
            else -> "离线，请检查设备上的 Flux 服务"
        }

    companion object {
        const val DESKTOP_SETUP = "电脑登录同一账号，在「设置 → 订阅与账号」点「允许手机访问」，再刷新这里。"
    }

    val platformLabel: String
        get() = when (platform) {
            "win32", "windows" -> "Windows"
            "darwin", "macos" -> "macOS"
            "linux" -> "Linux"
            "server" -> "服务器"
            "android" -> "Android"
            else -> platform.ifBlank { "未知" }
        }
}

class CloudApiException(
    val code: String,
    override val message: String,
    val httpStatus: Int? = null,
) : Exception(message)

/**
 * 账号云登录相关接口。
 *
 * 抽成接口只是为了让登录页能在 JVM 测试里注入假实现；生产环境仍然只用 [CloudApi]。
 */
interface CloudAuthApi {
    fun oauthStartUrl(
        provider: String,
        redirect: String = "flux://auth",
        codeChallenge: String = "",
    ): String

    suspend fun login(identifier: String, password: String): AccountSession

    suspend fun exchange(code: String, codeVerifier: String = ""): AccountSession

    /** 邮件发送与邮箱注册分别判断。探测失败不能推断注册无需验证码。 */
    suspend fun mailStatus(): MailStatus

    suspend fun sendRegisterCode(email: String)

    /** 注册并直接换回会话；邮件服务关闭时 [code] 可以省略。 */
    suspend fun register(
        email: String,
        username: String,
        password: String,
        code: String? = null,
    ): AccountSession

    suspend fun forgotPassword(email: String)

    /** 重置密码只返回服务端消息，不会带来登录态。 */
    suspend fun resetPassword(email: String, code: String, newPassword: String): String
}

interface BuiltinModelsApi {
    suspend fun builtinModels(accessToken: String): BuiltinModelStatus
}

internal const val INVALID_WEB_SESSION_URL = "账号云返回的登录链接无效"

private val LOOPBACK_HOSTS = setOf("127.0.0.1", "localhost", "::1")

private fun webSessionHost(uri: URI): String? =
    uri.host?.trim()
        ?.removeSurrounding("[", "]")
        ?.lowercase()
        ?.takeIf { it.isNotEmpty() }

private fun effectivePort(uri: URI): Int = when {
    uri.port != -1 -> uri.port
    uri.scheme?.lowercase() == "https" -> 443
    else -> 80
}

/**
 * 校验账号云 `webSession` 返回的网页地址。
 *
 * 生产环境只接受与 [cloudUrl] 同主机、同端口（默认端口规范化）的 https；
 * 本地 / 测试用 `http://127.0.0.1:<port>` 起假账号云时，允许同主机的 http。
 * 其它协议（`javascript:` / `data:` / `file:` 等）与跨主机跳转一律拒绝。
 *
 * 纯函数，方便 JVM 单测；错误文案不包含 token / code。
 */
internal fun validateWebSessionUrl(raw: String, cloudUrl: String): String {
    val text = raw.trim()
    val target = text.takeIf { it.isNotEmpty() }
        ?.let { runCatching { URI(it) }.getOrNull() }
    val cloud = cloudUrl.trim().takeIf { it.isNotEmpty() }
        ?.let { runCatching { URI(it) }.getOrNull() }
    if (target == null || cloud == null) {
        throw CloudApiException("invalid_response", INVALID_WEB_SESSION_URL)
    }

    val targetScheme = target.scheme?.lowercase()
    val cloudScheme = cloud.scheme?.lowercase()
    val targetHost = webSessionHost(target)
    val cloudHost = webSessionHost(cloud)
    val validScheme = (targetScheme == "http" || targetScheme == "https") &&
        (cloudScheme == "http" || cloudScheme == "https")
    val sameHost = targetHost != null && targetHost == cloudHost

    val allowed = validScheme && sameHost && when (cloudScheme) {
        "https" -> targetScheme == "https" && effectivePort(target) == effectivePort(cloud)
        else -> {
            // http 账号云只用于本机 / 测试；生产不会把归档地址放在裸 http 上。
            cloudHost in LOOPBACK_HOSTS && when (targetScheme) {
                "http" -> effectivePort(target) == effectivePort(cloud)
                // 回环 http 允许升级到同主机 https。
                "https" -> true
                else -> false
            }
        }
    }
    if (!allowed) {
        throw CloudApiException("invalid_response", INVALID_WEB_SESSION_URL)
    }
    return text
}

/** 账号云 REST 客户端：登录 / 换取 / 续期 / 设备列表 / 注册与找回密码。 */
class CloudApi(private val baseUrl: String = AccountSession.DEFAULT_CLOUD_URL) : CloudAuthApi, BuiltinModelsApi {
    private val json = Json {
        ignoreUnknownKeys = true
        explicitNulls = false
        isLenient = true
    }

    private val client = AccountTransport.client

    override suspend fun login(identifier: String, password: String): AccountSession =
        toSession(
            postJson(
                "api/auth/login/token",
                buildJsonObject {
                    put("identifier", identifier.trim())
                    put("password", password)
                }.toString(),
            ),
        )

    override suspend fun exchange(code: String, codeVerifier: String): AccountSession =
        toSession(
            postJson(
                "api/auth/exchange",
                buildJsonObject {
                    put("code", code.trim())
                    if (codeVerifier.isNotBlank()) put("code_verifier", codeVerifier)
                }.toString(),
            ),
        )

    override suspend fun mailStatus(): MailStatus =
        json.decodeFromString<MailStatus>(getJson("api/auth/mail-status?include_registration=true"))

    override suspend fun sendRegisterCode(email: String) {
        postJson(
            "api/auth/register/send-code",
            buildJsonObject { put("email", email.trim()) }.toString(),
        )
    }

    override suspend fun register(
        email: String,
        username: String,
        password: String,
        code: String?,
    ): AccountSession = toSession(
        postJson(
            "api/auth/register/token",
            buildJsonObject {
                put("email", email.trim())
                put("username", username.trim())
                put("password", password)
                if (!code.isNullOrBlank()) put("code", code.trim())
            }.toString(),
        ),
    )

    override suspend fun forgotPassword(email: String) {
        postJson(
            "api/auth/password/forgot",
            buildJsonObject { put("email", email.trim()) }.toString(),
        )
    }

    override suspend fun resetPassword(
        email: String,
        code: String,
        newPassword: String,
    ): String = postJson(
        "api/auth/password/reset",
        buildJsonObject {
            put("email", email.trim())
            put("code", code.trim())
            put("new_password", newPassword)
        }.toString(),
    )

    /**
     * 用当前 access token 换一次性网页登录地址（内置浏览器打开）。
     *
     * 账号云约定是 `POST /api/auth/web-session`（需 Bearer），不是 GET；
     * 空 body 用 `{}` 满足 JSON 请求体校验。
     */
    suspend fun webSession(accessToken: String): String {
        val text = postJson("api/auth/web-session", "{}", accessToken)
        val dto = try {
            json.decodeFromString<WebSessionResponse>(text)
        } catch (_: Exception) {
            throw CloudApiException("invalid_response", "账号云返回的登录链接无法解析")
        }
        val url = dto.url.trim()
        if (url.isBlank()) {
            throw CloudApiException("invalid_response", "账号云没有返回有效的登录链接")
        }
        // 进入内置浏览器前校验来源：只接受与账号云同主机（含默认端口规范化）的 http(s)，
        // 避免账号云被攻破或配置错误时把一次性 code 带去别的站点 / 非网页协议。
        return validateWebSessionUrl(url, baseUrl)
    }

    suspend fun checkAccess(accessToken: String) {
        getJson("api/auth/me", accessToken)
    }

    override suspend fun builtinModels(accessToken: String): BuiltinModelStatus =
        parseBuiltinModelStatus(getJson("api/me/builtin-models/status", accessToken))

    suspend fun refresh(refreshToken: String): AccountSession =
        toSession(
            postJson(
                "api/auth/token",
                buildJsonObject { put("refresh_token", refreshToken) }.toString(),
            ),
        )

    /** Revoke only this native login. No bearer header, redirects or automatic resubmission. */
    suspend fun logout(refreshToken: String) = withContext(Dispatchers.IO) {
        val endpoint = (baseUrl.trimEnd('/') + "/api/auth/logout/token").toHttpUrl()
        require(endpoint.isHttps || endpoint.host in LOOPBACK_HOSTS)
        require(refreshToken.isNotBlank())
        val payload = buildJsonObject { put("refresh_token", refreshToken) }.toString()
        val request = Request.Builder()
            .url(endpoint)
            .header("Accept", "application/json")
            .post(payload.toRequestBody("application/json; charset=utf-8".toMediaType()).oneDelivery())
            .build()
        val call = AccountTransport.gateway.newCall(request)
        call.timeout().timeout(5, TimeUnit.SECONDS)
        call.execute().use { response ->
            check(response.isSuccessful)
            check(json.parseToJsonElement(response.body?.string().orEmpty()).jsonObject["ok"] == JsonPrimitive(true))
        }
    }

    suspend fun devices(accessToken: String): List<DeviceInfo> = withContext(Dispatchers.IO) {
        val request = Request.Builder()
            .url("${baseUrl.trimEnd('/')}/api/devices")
            .header("Authorization", "Bearer $accessToken")
            .header("Accept", "application/json")
            .get()
            .build()
        json.decodeFromString(execute(request))
    }

    override fun oauthStartUrl(
        provider: String,
        redirect: String,
        codeChallenge: String,
    ): String {
        val base = "${baseUrl.trimEnd('/')}/api/auth/oauth/$provider/start?next=" +
            URLEncoder.encode(redirect, "UTF-8")
        if (codeChallenge.isBlank()) return base
        return "$base&code_challenge=${URLEncoder.encode(codeChallenge, "UTF-8")}" +
            "&code_challenge_method=S256"
    }

    private suspend fun gateway(method: String, session: AccountSession, body: String? = null): String =
        withContext(Dispatchers.IO) {
            require(baseUrl.startsWith("https://") && session.cloudUrl == baseUrl && session.isSignedIn)
            val request = Request.Builder().url("${baseUrl.trimEnd('/')}/api/me/newapi$method")
                .header("Authorization", "Bearer ${session.accessToken}")
            if (body != null) request.post(body.toRequestBody("application/json".toMediaType()))
            if (method == "/permit") return@withContext requestPermit(request.build())
            AccountTransport.gateway.newCall(request.build()).execute().use { response ->
                if (!response.isSuccessful) throw gatewayRejected(response.code)
                response.body?.string().orEmpty()
            }
        }

    suspend fun personalBinding(session: AccountSession, token: String? = null): Boolean {
        val result = when {
            token == null -> gateway("", session)
            token.isEmpty() -> gateway("/unbind", session, "{}")
            else -> gateway("", session, buildJsonObject { put("token", token) }.toString())
        }
        return json.decodeFromString<PersonalStatus>(result).bound
    }

    suspend fun permit(session: AccountSession, offer: BuiltinOffer, message: String): String {
        BuiltinPolicy.check(offer)
        val result = gateway("/permit", session, buildJsonObject {
            put("device_id", session.deviceId)
            put("model", offer.model)
            put("client_message_id", message)
            put("price_version", offer.version)
        }.toString())
        return json.decodeFromString<PersonalGrant>(result).id.also { require(it.startsWith("na_")) }
    }

    private fun toSession(text: String): AccountSession {
        val dto = json.decodeFromString<CloudTokenResponse>(text)
        if (dto.accessToken.isBlank()) throw CloudApiException("invalid_response", "账号云未返回有效会话")
        val now = System.currentTimeMillis() / 1000
        return AccountSession(
            cloudUrl = baseUrl,
            accessToken = dto.accessToken,
            refreshToken = dto.refreshToken,
            username = dto.user.username,
            displayName = dto.user.displayName ?: dto.user.username,
            email = dto.user.email ?: "",
            expiresAtEpochSec = if (dto.expiresIn > 0) now + dto.expiresIn else 0,
        )
    }

    private suspend fun postJson(
        path: String,
        body: String,
        accessToken: String = "",
    ): String = withContext(Dispatchers.IO) {
        val builder = Request.Builder()
            .url("${baseUrl.trimEnd('/')}/$path")
            .header("Accept", "application/json")
            .post(body.toRequestBody("application/json; charset=utf-8".toMediaType()))
        if (accessToken.isNotBlank()) {
            builder.header("Authorization", "Bearer $accessToken")
        }
        execute(builder.build())
    }

    private suspend fun getJson(path: String, accessToken: String = ""): String =
        withContext(Dispatchers.IO) {
            val builder = Request.Builder()
                .url("${baseUrl.trimEnd('/')}/$path")
                .header("Accept", "application/json")
                .get()
            if (accessToken.isNotBlank()) {
                builder.header("Authorization", "Bearer $accessToken")
            }
            execute(builder.build())
        }

    private fun execute(request: Request): String {
        val call = client.newCall(request)
        if (request.url.encodedPath.endsWith("/api/me/builtin-models/status")) call.timeout().timeout(10, TimeUnit.SECONDS)
        val response = call.execute()
        response.use {
            val text = it.body?.string().orEmpty()
            if (it.isSuccessful) return text
            throw parseCloudError(text, it.code)
        }
    }
}

/**
 * 账号云错误体解析：复用 FluxApi 的严格解析，兼容
 * `{"detail":"中文"}`、`{"detail":[{"msg":"中文"}]}` 与 `{"message":"中文"}`。
 */
internal fun parseCloudError(text: String, status: Int): CloudApiException {
    val info = parseApiError(text, status)
    return CloudApiException(info.code, info.message, status)
}

/** OAuth 回跳（flux://auth?code=...）把授权码交给登录页。 */
object CloudAuthBus {
    // The redirect may start a new Android process before the login screen is composed.
    private val pending = Channel<String>(capacity = 4)
    val codes = pending.receiveAsFlow()

    fun publish(code: String) {
        if (code.isNotBlank()) pending.trySend(code)
    }
}
