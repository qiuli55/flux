package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.flow.MutableSharedFlow

/**
 * `flux://mcp-link?status=success&connector_id=...` 回跳。
 *
 * 只用于「授权已在服务端完成，请刷新连接器状态」；**不再回传 code**——授权码
 * 已经在统一 HTTPS 回调里被服务端消费，客户端重复 POST 只会拿到「已使用」。
 */
data class McpLinkEvent(val status: String, val connectorId: String)

/** MCP 授权回跳总线；与 [CloudAuthBus] / [GitHubLinkBus] 完全独立。 */
object McpLinkBus {
    val events = MutableSharedFlow<McpLinkEvent>(extraBufferCapacity = 4)

    fun publish(status: String, connectorId: String) {
        events.tryEmit(McpLinkEvent(status = status, connectorId = connectorId))
    }
}
