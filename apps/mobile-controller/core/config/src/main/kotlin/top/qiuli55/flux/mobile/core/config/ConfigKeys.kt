package top.qiuli55.flux.mobile.core.config

/**
 * 远程配置 `client_config` 的键（05 第 10.3 节）。
 *
 * 来源：更新清单 `latest.json` 中的 `client_config` 对象；未提供或解析失败时使用内置默认值。
 */
object ConfigKeys {
    const val LARGE_TEXT_THRESHOLD = "large_text_threshold"
    const val ATTACHMENT_MAX_BYTES = "attachment_max_bytes"
    const val ATTACHMENT_MAX_FILES = "attachment_max_files"
    const val EXTRACT_MIN_CHARS = "extract_min_chars"
    const val GEMINI_OPENAI_BASE_URL = "gemini_openai_base_url"

    const val FEATURES = "features"
    const val FEATURE_SKILLS = "skills"
    const val FEATURE_REQUEST_CONNECTORS = "request_connectors"
    const val FEATURE_ASSISTANT_SPACE = "assistant_space"
    const val FEATURE_NOTIFICATIONS = "notifications"

    /** 05 第 10.3 节的内置默认值。 */
    const val DEFAULT_LARGE_TEXT_THRESHOLD = 8000
    const val DEFAULT_ATTACHMENT_MAX_BYTES = 52_428_800L
    const val DEFAULT_ATTACHMENT_MAX_FILES = 5
    const val DEFAULT_EXTRACT_MIN_CHARS = 200
}
