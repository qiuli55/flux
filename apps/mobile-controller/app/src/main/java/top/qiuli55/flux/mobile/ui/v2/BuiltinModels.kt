package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.produceState
import kotlinx.coroutines.CancellationException
import top.qiuli55.flux.mobile.data.FluxEnv

@Composable
internal fun personalModelChoices(agentId: String, mode: String, enabled: Boolean, account: Any?, node: Any?): List<V2ModelOption> {
    if (!enabled || mode != "normal" || agentId.isBlank()) return emptyList()
    val runtime = V2Registry.agents.firstOrNull { it.id == agentId }?.runtime ?: return emptyList()
    return key(account, node, agentId, runtime) {
        val options by produceState<List<V2ModelOption>>(emptyList()) {
            repeat(2) { attempt ->
                try {
                    value = FluxEnv.api(FluxEnv.configWithFreshToken()).personalModels(runtime).map {
                        V2ModelOption(it.model, it.label.ifBlank { it.model }, it.selector,
                            "内置网关", "消耗个人网关额度", it)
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
