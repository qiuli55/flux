package top.qiuli55.flux.mobile.ui.v2

/** 只复用工作区已经拉取的状态，不在首屏触发模型或网络请求。 */
enum class FirstChatStep(val message: String, val action: String) {
    Start("选择 Agent 和模型，开始第一段对话。", "新建对话"),
    Connect("先在电脑的「能力资源」里接入 Agent。", "刷新 Agent"),
    Retry("暂时无法读取 Agent 列表。", "重试"),
}

internal fun V2AppState.firstChatStep(): FirstChatStep? = when {
    boot != V2Boot.READY || !conversationsLoaded || tasks.isNotEmpty() ||
        refreshing || conversationsError != null || agentsLoading -> null
    agents.any { it.runtime != "kiro" && it.sdkReady != false } -> FirstChatStep.Start
    agentsError != null -> FirstChatStep.Retry
    else -> FirstChatStep.Connect
}
