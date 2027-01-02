package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import top.qiuli55.flux.mobile.data.BuiltinPolicy
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.BuiltinOffer

internal fun builtinLoginChoices(signedIn: Boolean): List<V2ModelOption> = if (signedIn) {
    emptyList()
} else {
    listOf(
        V2ModelOption(
            model = "flux-builtin",
            label = "Flux 内置模型",
            keyId = "flux:login",
            sourceLabel = "Flux 内置模型",
            sourceKind = "登录后使用",
            loginRequired = true,
        ),
    )
}

private fun List<BuiltinOffer>.options(stale: Boolean = false) = map {
    V2ModelOption(it.model, it.label.ifBlank { it.model }, it.selector, "Flux 内置模型",
        if (stale) "上次可用 · 发送时复核授权" else "使用账号余额", it)
}

internal fun builtinModelChoices(
    status: BuiltinModelStatus?,
    offers: List<BuiltinOffer>,
    directoryError: Boolean,
    statusError: String? = null,
    loading: Boolean = false,
    directoryLoading: Boolean = false,
    directoryMessage: String? = null,
    confirmed: List<BuiltinOffer> = emptyList(),
): List<V2ModelOption> {
    // A warm start may use only the last confirmed intersection for this exact account + node + Agent.
    // A fresh catalog by itself is never an entitlement. Each turn still requires a new cloud permit.
    val stale = directoryError || statusError != null || status == null
    val available = when {
        status != null && !stale -> status.allowed(offers)
        status != null -> status.allowed(confirmed)
        loading || statusError != null -> confirmed.filter { BuiltinPolicy.allows(it) }
        else -> emptyList()
    }
    if (available.isNotEmpty()) return available.options(stale)
    val reason = when {
        statusError != null -> statusError.removeSuffix("，点击重试") + "，点击重试"
        status?.hasInsufficientBalance == true -> "余额不足，请先充值"
        status != null && !status.isReady -> status.reason.orEmpty().ifBlank { "内置模型暂不可用" } + "，点击重试"
        directoryError -> directoryMessage ?: "模型目录读取失败，点击重试"
        status == null && loading -> "正在读取模型状态"
        status == null -> "未获取到模型状态，点击重试"
        status.models.isEmpty() -> "当前账号暂无可用的内置国模，点击刷新"
        offers.isNotEmpty() && offers.none { BuiltinPolicy.allows(it) } -> "暂无可用的内置国模，点击刷新"
        directoryLoading -> "正在读取模型目录"
        offers.isEmpty() -> "当前 Agent 的内置模型目录为空，点击重试"
        else -> "当前 Agent 没有匹配的已授权模型，点击重试"
    }
    return listOf(V2ModelOption(
        model = "flux-builtin", label = "Flux 内置模型", keyId = "flux:builtin",
        sourceLabel = "Flux 内置模型", sourceKind = reason,
    ))
}

internal data class PersonalChoices(
    val models: List<V2ModelOption> = emptyList(),
    val refresh: (Boolean) -> Unit = {},
)

@Composable
internal fun personalModelChoices(
    vm: V2AppViewModel?, agent: V2Agent?, enabled: Boolean,
): PersonalChoices {
    if (!enabled || vm == null || agent == null || !agent.supportsPersonalModels()) return PersonalChoices()
    val app by vm.state.collectAsState()
    val account = app.account ?: return PersonalChoices(builtinLoginChoices(false))
    val key = builtinScope(account, agent) ?: return PersonalChoices()
    val entries by vm.directories.entries.collectAsState()
    val directory = entries[key]
    val authorized = app.builtinModels?.let { it.isReady && !it.hasInsufficientBalance && it.models.isNotEmpty() }
    LaunchedEffect(vm, key, authorized == true) { vm.loadPersonalModels(key) }
    val options = builtinModelChoices(
        app.builtinModels, directory?.raw ?: directory?.confirmed.orEmpty(), directory?.error != null,
        app.builtinModelsError, app.builtinModelsLoading,
        directory == null || directory.loading, directory?.error, directory?.confirmed.orEmpty(),
    )
    return PersonalChoices(options) { force -> vm.loadPersonalModels(key, force) }
}
