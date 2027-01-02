package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.produceState
import kotlinx.coroutines.CancellationException
import top.qiuli55.flux.mobile.data.FluxEnv

@Composable
internal fun personalModelChoices(agentId: String, mode: String, enabled: Boolean, account: Any?, node: Any?): List<V2ModelOption> {
    if (!enabled || mode != "normal") return emptyList()
    val runtime = demoAgent(agentId).runtime
    return key(account, node, agentId, runtime) {
        val options by produceState<List<V2ModelOption>>(emptyList()) {
            try {
                value = FluxEnv.api(FluxEnv.configWithFreshToken()).personalModels(runtime).map {
                    V2ModelOption(it.model, it.label.ifBlank { it.model }, it.selector,
                        "Flux 内置 · New API", "消耗个人网关额度", it)
                }
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (_: Exception) {
                // 老节点不支持目录，仍可使用原生模型和自备密钥。
                value = emptyList()
            }
        }
        options
    }
}
