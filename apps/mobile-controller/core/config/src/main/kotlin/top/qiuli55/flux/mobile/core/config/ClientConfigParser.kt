package top.qiuli55.flux.mobile.core.config

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.json.Json

/**
 * `client_config` 解析器（05 第 10.3 节）。
 *
 * 规则：未提供、JSON 非法、字段类型不符时使用**内置默认值**；单字段值不合法
 * （例如非正数）时该字段回落默认，而不是整份配置丢失。未知键忽略，便于服务端
 * 先下发新键。
 */
object ClientConfigParser {

    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
    }

    fun parse(raw: String?): ClientConfig {
        if (raw.isNullOrBlank()) return ClientConfig.DEFAULT
        val dto = try {
            json.decodeFromString<ClientConfigDto>(raw)
        } catch (error: Exception) {
            // SerializationException / IllegalArgumentException：整份配置回落到内置默认。
            return ClientConfig.DEFAULT
        }
        return dto.toDomain()
    }

    @Serializable
    private data class ClientConfigDto(
        @SerialName(ConfigKeys.LARGE_TEXT_THRESHOLD)
        val largeTextThreshold: Int = ConfigKeys.DEFAULT_LARGE_TEXT_THRESHOLD,
        @SerialName(ConfigKeys.ATTACHMENT_MAX_BYTES)
        val attachmentMaxBytes: Long = ConfigKeys.DEFAULT_ATTACHMENT_MAX_BYTES,
        @SerialName(ConfigKeys.ATTACHMENT_MAX_FILES)
        val attachmentMaxFiles: Int = ConfigKeys.DEFAULT_ATTACHMENT_MAX_FILES,
        @SerialName(ConfigKeys.EXTRACT_MIN_CHARS)
        val extractMinChars: Int = ConfigKeys.DEFAULT_EXTRACT_MIN_CHARS,
        @SerialName(ConfigKeys.GEMINI_OPENAI_BASE_URL)
        val geminiOpenAiBaseUrl: String? = null,
        @SerialName(ConfigKeys.FEATURES)
        val features: FeaturesDto = FeaturesDto(),
    ) {
        fun toDomain(): ClientConfig = ClientConfig(
            largeTextThreshold = largeTextThreshold.takeIf { it > 0 }
                ?: ConfigKeys.DEFAULT_LARGE_TEXT_THRESHOLD,
            attachmentMaxBytes = attachmentMaxBytes.takeIf { it > 0 }
                ?: ConfigKeys.DEFAULT_ATTACHMENT_MAX_BYTES,
            attachmentMaxFiles = attachmentMaxFiles.takeIf { it > 0 }
                ?: ConfigKeys.DEFAULT_ATTACHMENT_MAX_FILES,
            extractMinChars = extractMinChars.takeIf { it > 0 }
                ?: ConfigKeys.DEFAULT_EXTRACT_MIN_CHARS,
            geminiOpenAiBaseUrl = geminiOpenAiBaseUrl?.trim()?.takeIf { it.isNotEmpty() },
            features = ClientFeatures(
                skills = features.skills,
                requestConnectors = features.requestConnectors,
                assistantSpace = features.assistantSpace,
                notifications = features.notifications,
            ),
        )
    }

    @Serializable
    private data class FeaturesDto(
        @SerialName(ConfigKeys.FEATURE_SKILLS)
        val skills: Boolean = false,
        @SerialName(ConfigKeys.FEATURE_REQUEST_CONNECTORS)
        val requestConnectors: Boolean = false,
        @SerialName(ConfigKeys.FEATURE_ASSISTANT_SPACE)
        val assistantSpace: Boolean = false,
        @SerialName(ConfigKeys.FEATURE_NOTIFICATIONS)
        val notifications: Boolean = false,
    )
}
