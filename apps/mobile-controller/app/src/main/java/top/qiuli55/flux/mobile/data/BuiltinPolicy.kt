package top.qiuli55.flux.mobile.data

/**
 * The account cloud approves individual IDs. Also guard old device directories, cached offers
 * and restored tasks locally. Only versioned IDs of known families can qualify. Never infer
 * a model from its label or forward a normalized ID in place of the actual gateway ID.
 */
internal object BuiltinPolicy {
    const val RESELECT = "Flux 内置模型暂只提供国模，请重新选择模型"

    private val version = """[0-9]+(?:\.[0-9]+)?"""
    private val families = Regex(
        """deepseek-v$version-(?:pro|flash)|glm-$version(?:-flashx?)?|""" +
            """kimi-k$version(?:-pro|-flash)?|mimo-v$version-(?:pro|flash)|""" +
            """minimax-m$version(?:-flash)?|qwen$version-(?:max|plus|flash)|""" +
            """seed-(?:$version-(?:pro|turbo)(?:-[0-9]{4})?|code|evolving)|step-$version""",
    )
    private val hiddenLabel = Regex(
        """(?:^|[^a-z0-9])(?:free|deprecated|retired|obsolete|legacy)(?:$|[^a-z0-9])|免费|已下线|已弃用|已淘汰""",
        RegexOption.IGNORE_CASE,
    )

    fun allows(id: String?, label: String = ""): Boolean =
        id != null && id.length in 1..128 && id.all { it.code < 128 } &&
            families.matches(id.lowercase()) && !hiddenLabel.containsMatchIn(label)

    fun allows(offer: BuiltinOffer) = allows(offer.model, offer.label)

    fun check(offer: BuiltinOffer) {
        if (!allows(offer)) throw FluxApiException("unsupported_route", RESELECT)
    }
}
