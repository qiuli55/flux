package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.produceState
import kotlinx.coroutines.CancellationException
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.FluxEnv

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

internal fun builtinModelChoices(
    status: BuiltinModelStatus?,
    offers: List<top.qiuli55.flux.mobile.data.BuiltinOffer>,
    directoryError: Boolean,
): List<V2ModelOption> {
    val entitled = status?.takeIf { it.isReady && !it.hasInsufficientBalance }?.models.orEmpty()
    val available = offers.filter { offer -> entitled.any { it.id == offer.model } }.map {
        V2ModelOption(it.model, it.label.ifBlank { it.model }, it.selector,
            "Flux 内置模型", "使用账号余额", it)
    }
    if (available.isNotEmpty()) return available
    val reason = when {
        directoryError -> "模型目录读取失败，点击重试"
        status == null -> "正在读取模型状态"
        status.hasInsufficientBalance -> "余额不足，请先充值"
        !status.isReady -> status.reason.orEmpty().ifBlank { "等待模型服务恢复" }
        else -> "正在同步模型目录，点击重试"
    }
    return listOf(V2ModelOption(
        model = "flux-builtin",
        label = "Flux 内置模型",
        keyId = "flux:builtin",
        sourceLabel = "Flux 内置模型",
        sourceKind = reason,
        loginRequired = false,
    ))
}

@Composable
internal fun personalModelChoices(
    agentId: String,
    enabled: Boolean,
    accountKey: String,
    nodeKey: String,
    status: BuiltinModelStatus?,
    statusError: String? = null,
): List<V2ModelOption> {
    if (!enabled) return emptyList()
    val runtime = if (agentId.isBlank()) "dsh" else V2Registry.agents.firstOrNull { it.id == agentId }?.runtime ?: "dsh"
    return key(accountKey, nodeKey, agentId, runtime, status?.observedAt, status?.models, statusError) {
        val options by produceState<List<V2ModelOption>>(emptyList()) {
            var directoryFailed = false
            repeat(2) { attempt ->
                try {
                    val catalog = FluxEnv.api(FluxEnv.configWithFreshToken()).personalModels(runtime)
                    value = builtinModelChoices(status, catalog, directoryError = false)
                    return@produceState
                } catch (cancel: CancellationException) {
                    throw cancel
                } catch (_: Exception) {
                    directoryFailed = true
                    if (attempt == 0) kotlinx.coroutines.delay(1500)
                }
            }
            if (statusError != null) {
                value = listOf(V2ModelOption(
                    model = "flux-builtin",
                    label = "Flux 内置模型",
                    keyId = "flux:builtin",
                    sourceLabel = "Flux 内置模型",
                    sourceKind = statusError,
                ))
            } else {
                value = builtinModelChoices(status, emptyList(), directoryError = directoryFailed)
            }
        }
        options
    }
}
