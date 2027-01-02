package top.qiuli55.flux.mobile.core.network.dto.auth

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/**
 * 账号服务登录/注册 DTO（04 第 3 节，字段对照 main `Account.kt`）。
 *
 * 这里只放协议字段；令牌的存储与刷新归 FE-04。
 */

/** 3.1 响应中的 `user`。 */
@Serializable
data class CloudUserDto(
    val id: Int = 0,
    val email: String? = null,
    val username: String = "",
    @SerialName("display_name") val displayName: String? = null,
)

/** 3.1 / 3.2 / 3.3 的会话响应（非信封）。 */
@Serializable
data class AuthTokenResponseDto(
    @SerialName("access_token") val accessToken: String = "",
    @SerialName("refresh_token") val refreshToken: String = "",
    @SerialName("expires_in") val expiresIn: Int = 0,
    val user: CloudUserDto = CloudUserDto(),
)

/** 3.1 邮箱登录请求。 */
@Serializable
data class LoginRequestDto(
    val identifier: String,
    val password: String,
)

/** 3.2 一次性登录码换会话。 */
@Serializable
data class ExchangeRequestDto(
    val code: String,
    @SerialName("code_verifier") val codeVerifier: String? = null,
)

/** 3.3 续期。 */
@Serializable
data class RefreshTokenRequestDto(
    @SerialName("refresh_token") val refreshToken: String,
)

/** 邮件服务状态。 */
@Serializable
data class MailStatusDto(
    val enabled: Boolean = false,
)

/** 注册验证码请求。 */
@Serializable
data class RegisterSendCodeRequestDto(
    val email: String,
)

/** 注册并换回会话（main 的 register/token）。 */
@Serializable
data class RegisterTokenRequestDto(
    val email: String,
    val username: String,
    val password: String,
    val code: String? = null,
)

/** 找回密码：发送重置邮件。 */
@Serializable
data class PasswordForgotRequestDto(
    val email: String,
)

/** 找回密码：用邮件里的 token 重置。 */
@Serializable
data class PasswordResetRequestDto(
    val email: String,
    val code: String,
    @SerialName("new_password") val newPassword: String,
)

/** 一次性网页登录地址（main 的 web-session）。 */
@Serializable
data class WebSessionResponseDto(
    val url: String = "",
    @SerialName("expires_in") val expiresIn: Int = 0,
)
