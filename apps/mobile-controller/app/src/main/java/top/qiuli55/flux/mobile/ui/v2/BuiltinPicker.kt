package top.qiuli55.flux.mobile.ui.v2

import top.qiuli55.flux.mobile.data.BuiltinPolicy

// Apply version preferences only to eligible offers from this account and runtime.
// Do not remove a distinct tier or change an existing task binding.
private val replacedBy = mapOf(
    "deepseek-v4-flash" to "deepseek-v4.1-flash",
    "glm-5.3" to "glm-5.4",
    "kimi-k3" to "kimi-k3.1-pro",
    "minimax-m3" to "minimax-m4",
    "qwen3.8-max" to "qwen4-max",
)

internal fun visibleBuiltinChoices(options: List<V2ModelOption>): List<V2ModelOption> {
    val candidates = options.filter { option ->
        val offer = option.builtin ?: return@filter option.keyId != "flux:newapi"
        option.model == offer.model && BuiltinPolicy.allows(offer)
    }
    val ids = candidates.mapNotNull { it.builtin?.model?.lowercase() }.toSet()
    val visible = candidates.filter { option ->
        val id = option.builtin?.model?.lowercase() ?: return@filter true
        replacedBy[id] !in ids
    }
    if (visible.isNotEmpty() || options.none { it.builtin != null }) return visible
    return listOf(V2ModelOption(
        model = "flux-builtin", label = "Flux 内置模型", keyId = "flux:builtin",
        sourceLabel = "Flux 内置模型", sourceKind = "暂无可用的内置国模，点击刷新",
    ))
}
