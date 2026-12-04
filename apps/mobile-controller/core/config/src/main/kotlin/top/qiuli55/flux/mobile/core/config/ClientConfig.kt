package top.qiuli55.flux.mobile.core.config

/**
 * 远程配置的客户端视图（05 第 10.3 节）。
 *
 * 只包含首版需要的参数；字段缺省或被解析为空时由 [ClientConfigParser] 回落到内置默认值。
 */
data class ClientConfig(
    /** 超过此字符数的粘贴内容按大文本处理（02 第 4.5 节）。 */
    val largeTextThreshold: Int = ConfigKeys.DEFAULT_LARGE_TEXT_THRESHOLD,
    /** 单个附件上限，与服务端一致。 */
    val attachmentMaxBytes: Long = ConfigKeys.DEFAULT_ATTACHMENT_MAX_BYTES,
    val attachmentMaxFiles: Int = ConfigKeys.DEFAULT_ATTACHMENT_MAX_FILES,
    /** 网页正文提取结果少于此字符数时视为提取失败（05 第 7.3 节）。 */
    val extractMinChars: Int = ConfigKeys.DEFAULT_EXTRACT_MIN_CHARS,
    /** Gemini 的 OpenAI 兼容端点；未下发时要求用户手动填写。 */
    val geminiOpenAiBaseUrl: String? = null,
    val features: ClientFeatures = ClientFeatures.ALL_OFF,
) : FeatureFlags {

    override val skills: Boolean get() = features.skills
    override val requestConnectors: Boolean get() = features.requestConnectors
    override val assistantSpace: Boolean get() = features.assistantSpace
    override val notifications: Boolean get() = features.notifications

    override fun get(flag: FeatureFlag): Boolean = features[flag]

    companion object {
        /** 内置默认配置。 */
        val DEFAULT = ClientConfig()
    }
}
