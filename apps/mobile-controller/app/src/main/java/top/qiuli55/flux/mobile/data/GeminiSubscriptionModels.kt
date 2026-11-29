package top.qiuli55.flux.mobile.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement

/**
 * Gemini 订阅状态（/api/v1/gemini）。
 *
 * 个人用户不是 OAuth：[personalPath] 指向 Google AI Studio API Key + 密钥库；
 * [loggedIn] 只在企业 OAuth 成功且项目就绪时为 true。后端不下发任何令牌。
 */
@Serializable
data class GeminiAccountStatus(
    @SerialName("logged_in") val loggedIn: Boolean = false,
    val authorized: Boolean = false,
    @SerialName("auth_mode") val authMode: String = "none",
    val email: String? = null,
    val name: String? = null,
    @SerialName("project_id") val projectId: String? = null,
    val location: String? = null,
    /** disconnected / pending / needs_reauth / needs_project / connected / failed / unavailable */
    val status: String = "disconnected",
    val message: String = "",
    @SerialName("personal_path") val personalPath: GeminiPersonalPath? = null,
    @SerialName("has_api_key") val hasApiKey: Boolean = false,
    @SerialName("oauth_ready") val oauthReady: Boolean = false,
    @SerialName("oauth_redirect_uri") val oauthRedirectUri: String = "",
    @SerialName("default_location") val defaultLocation: String = "global",
    @SerialName("pending_login") val pendingLogin: GeminiLoginSession? = null,
    val quota: GeminiQuota? = null,
    @SerialName("cloud_managed") val cloudManaged: Boolean = false,
    @SerialName("cloud_ready") val cloudReady: Boolean = false,
    @SerialName("cloud_error") val cloudError: String? = null,
    val error: String? = null,
    @SerialName("updated_at") val updatedAt: String? = null,
)

/** 个人官方路径说明：API Key + 密钥库，明确不是 Antigravity 登录。 */
@Serializable
data class GeminiPersonalPath(
    val mode: String = "api_key",
    val title: String = "",
    val message: String = "",
    @SerialName("docs_url") val docsUrl: String = "https://aistudio.google.com/apikey",
    @SerialName("api_key_docs_url") val apiKeyDocsUrl: String =
        "https://ai.google.dev/gemini-api/docs/api-key",
    @SerialName("antigravity_faq_url") val antigravityFaqUrl: String =
        "https://antigravity.google/docs/faq/",
    @SerialName("key_provider") val keyProvider: String = "gemini",
    @SerialName("antigravity_login_supported") val antigravityLoginSupported: Boolean = false,
)

/** 额度口径：尚未接入官方接口，不展示任何编造数字，也不把失败当成已用尽。 */
@Serializable
data class GeminiQuota(
    @SerialName("official_quota_wired") val officialQuotaWired: Boolean = false,
    @SerialName("official_quota_error") val officialQuotaError: String? = null,
    @SerialName("local_usage") val localUsage: JsonElement? = null,
    val message: String = "",
)

/** 企业 Google Cloud OAuth 登录会话；授权完成后自动回跳并轮询到 success。 */
@Serializable
data class GeminiLoginSession(
    @SerialName("login_id") val loginId: String = "",
    /** pending / success / failed */
    val status: String = "pending",
    val message: String = "",
    val email: String = "",
    @SerialName("auth_mode") val authMode: String = "enterprise",
    @SerialName("authorize_url") val authorizeUrl: String = "",
    @SerialName("redirect_uri") val redirectUri: String = "",
    @SerialName("expires_in") val expiresIn: Int = 0,
    @SerialName("logged_in") val loggedIn: Boolean = false,
    @SerialName("needs_project") val needsProject: Boolean = false,
    @SerialName("project_id") val projectId: String? = null,
) {
    val isPending: Boolean get() = status == "pending" || status == "starting"
}

@Serializable
data class GeminiLogoutResult(
    val removed: Boolean = false,
    val status: GeminiAccountStatus = GeminiAccountStatus(),
)
