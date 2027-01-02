package top.qiuli55.flux.mobile.data

import java.net.URI
import java.time.Instant
import java.time.format.DateTimeParseException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

@Serializable
data class BuiltinOffer(
    @SerialName("model_id") val model: String,
    @SerialName("offer_id") val offer: String,
    @SerialName("price_version") val version: String,
    @SerialName("display_name") val label: String = "",
) {
    val selector get() = "flux:newapi"
}

@Serializable
internal data class BuiltinCatalog(val mock: Boolean, val personal: Boolean = false, val items: List<BuiltinOffer>)

@Serializable
internal data class PersonalGrant(@SerialName("grant_id") val id: String)

@Serializable
internal data class PersonalStatus(val bound: Boolean)

/** Account-cloud entitlement and balance. Managed model keys never enter this response. */
@Serializable
data class BuiltinModelStatus(
    val state: String = "",
    val reason: String? = null,
    @SerialName("balance_minor") val balanceMinor: Long? = null,
    val currency: String = "",
    @SerialName("observed_at") val observedAt: String = "",
    val models: List<BuiltinModel> = emptyList(),
    @SerialName("available_actions") val availableActions: List<String> = emptyList(),
    @SerialName("action_links") val actionLinks: BuiltinActionLinks = BuiltinActionLinks(),
) {
    val isReady: Boolean get() = state == "ready"
    val hasInsufficientBalance: Boolean get() = state == "zero_balance" || (isReady && balanceMinor == 0L)
    val rechargeUrl: String?
        get() = (actionLinks.topUp ?: actionLinks.recharge).validActionUrl(availableActions, "top_up", "recharge")
    val usageRecordsUrl: String?
        get() = actionLinks.usageRecords.validActionUrl(availableActions, "usage_records")
    val canRefresh: Boolean get() = "refresh" in availableActions

}

@Serializable
data class BuiltinModel(
    val id: String = "",
    @SerialName("display_name") val displayName: String = "",
)

@Serializable
data class BuiltinActionLinks(
    @SerialName("top_up") val topUp: String? = null,
    val recharge: String? = null,
    val refresh: String? = null,
    @SerialName("usage_records") val usageRecords: String? = null,
)

private fun String?.validActionUrl(actions: List<String>, vararg action: String): String? {
    if (action.none { it in actions }) return null
    val value = this?.trim()?.takeIf { it.isNotEmpty() } ?: return null
    val uri = runCatching { URI(value) }.getOrNull() ?: return null
    return value.takeIf {
        uri.scheme == "https" &&
            !uri.host.isNullOrBlank() && uri.userInfo == null && uri.fragment == null
    }
}

internal fun parseBuiltinModelStatus(text: String): BuiltinModelStatus {
    val status = Json { ignoreUnknownKeys = true }.decodeFromString<BuiltinModelStatus>(text)
    val actions = status.availableActions.mapNotNull {
        when (it) {
            "top_up", "recharge" -> "top_up"
            "refresh" -> "refresh"
            "usage_records" -> "usage_records"
            else -> null
        }
    }.distinct()
    val links = status.actionLinks.copy(topUp = status.actionLinks.topUp ?: status.actionLinks.recharge)
    require(status.state in setOf(
        "pending", "retrying", "ready", "zero_balance", "rate_limited",
        "blocked", "disabled", "unavailable", "failed",
    )) {
        "内置模型状态无效"
    }
    require(status.models.all { it.id.isNotBlank() && it.displayName.isNotBlank() }) { "内置模型列表包含无效模型" }
    require(status.models.map { it.id }.distinct().size == status.models.size &&
        status.models.map { it.displayName }.distinct().size == status.models.size) { "内置模型列表包含重复模型" }
    require(status.balanceMinor == null || status.balanceMinor >= 0) { "内置模型余额格式无效" }
    require(status.balanceMinor == null || status.currency.matches(Regex("[A-Za-z]{3}"))) { "内置模型币种无效" }
    if (status.observedAt.isNotBlank()) {
        try {
            Instant.parse(status.observedAt)
        } catch (_: DateTimeParseException) {
            throw IllegalArgumentException("内置模型状态时间无效")
        }
    }
    return status.copy(
        availableActions = actions, actionLinks = links,
        models = status.models.filter { BuiltinPolicy.allows(it.id, it.displayName) },
    )
}

internal fun builtinBalanceLabel(status: BuiltinModelStatus?): String {
    val minor = status?.balanceMinor ?: return "暂不可用"
    val currency = status.currency.trim().uppercase()
    if (currency.isBlank()) return "暂不可用"
    val whole = minor / 100
    val fraction = (minor % 100).toString().padStart(2, '0').trimEnd('0')
    val amount = if (fraction.isEmpty()) whole.toString() else "$whole.$fraction"
    return when (currency) {
        "CNY" -> "¥$amount"
        "USD" -> "$$amount"
        else -> "$amount $currency"
    }
}

internal fun builtinStateLabel(status: BuiltinModelStatus?, loading: Boolean): String = when {
    loading && status == null -> "正在读取"
    status == null -> "暂不可用"
    status.hasInsufficientBalance -> "额度不足"
    status.state == "rate_limited" -> "请求过于频繁"
    status.isReady && status.models.isEmpty() -> "暂无可用模型"
    status.isReady -> "已开通"
    status.state == "pending" || status.state == "retrying" -> "开户中"
    status.state == "unavailable" || status.state == "failed" -> "服务异常"
    else -> "尚未开通"
}
