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

@Composable
internal fun personalModelChoices(
    agentId: String,
    enabled: Boolean,
    accountKey: String,
    nodeKey: String,
    status: BuiltinModelStatus?,
): List<V2ModelOption> {
    if (!enabled || agentId.isBlank()) return emptyList()
    val runtime = V2Registry.agents.firstOrNull { it.id == agentId }?.runtime ?: return emptyList()
    return key(accountKey, nodeKey, agentId, runtime, status?.observedAt, status?.models) {
        val options by produceState<List<V2ModelOption>>(emptyList()) {
            val entitled = status?.takeIf { it.isReady && !it.hasInsufficientBalance }?.models.orEmpty()
            if (entitled.isEmpty()) return@produceState
            repeat(2) { attempt ->
                try {
                    val catalog = FluxEnv.api(FluxEnv.configWithFreshToken()).personalModels(runtime)
                    value = catalog.filter { offer -> entitled.any { model -> model.id == offer.model } }.map {
                        V2ModelOption(it.model, it.label.ifBlank { it.model }, it.selector,
                            "Flux 内置模型", "使用账号余额", it)
                    }
                    return@produceState
                } catch (cancel: CancellationException) {
                    throw cancel
                } catch (_: Exception) {
                    // 老节点不支持目录，仍可使用原生模型和自备密钥。
                    if (attempt == 0) kotlinx.coroutines.delay(1500)
                }
            }
        }
        options
    }
}
