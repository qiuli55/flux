package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.flow.MutableSharedFlow

/**
 * `flux://github-link?...` 回跳内容。
 *
 * 统一 HTTPS 回调之后，后端已经完成换票，只会带回 `status=success`；老客户端
 * 仍可能直接带回 `code` + `state`，两条路径都要兼容。
 */
data class GitHubLinkCode(
    val code: String = "",
    val state: String = "",
    val status: String = "",
) {
    /** 仍带 code + state：走旧的授权码换票（不要把已消费的 code 重发）。 */
    val requiresTokenExchange: Boolean
        get() = code.isNotBlank() && state.isNotBlank()

    /**
     * 后端已换票成功，只需刷新 `github/status`。
     *
     * 严格只认 `status=success`（忽略大小写与首尾空白）。`error` / `denied` 等其它
     * 非空 status 不是刷新信号，否则任意 `flux://github-link?status=xxx` 都会弹出
     * 「GitHub 账号已连接」。
     */
    val isRefreshOnly: Boolean
        get() = !requiresTokenExchange && status.trim().equals("success", ignoreCase = true)
}

/**
 * GitHub 仓库权限授权回跳总线。
 *
 * 与云账号登录的 [CloudAuthBus]（`flux://auth`）分开：两条链路的 code 不能混用。
 */
object GitHubLinkBus {
    val events = MutableSharedFlow<GitHubLinkCode>(extraBufferCapacity = 4)

    fun publish(code: String, state: String, status: String = "") {
        if (code.isNotBlank() && state.isNotBlank()) {
            events.tryEmit(GitHubLinkCode(code = code, state = state))
        } else if (status.isNotBlank()) {
            events.tryEmit(GitHubLinkCode(status = status))
        }
    }
}
