package top.qiuli55.flux.mobile.core.model

import java.time.Instant

/**
 * 当前账号下执行设备（用户电脑）的在线状态。
 *
 * 来源：docs/ENGINEERING.md 5.2.7。多台电脑时按用户选中的设备。
 */
data class ComputerPresence(
    val deviceId: String?,
    val state: PresenceState,
    val lastSeenAt: Instant?,
    val source: PresenceSource,
)

/** 电脑在线状态。网络不通或接口未就绪时为 [UNKNOWN]。 */
enum class PresenceState {
    ONLINE,
    OFFLINE,
    UNKNOWN,
}

/**
 * 状态的来源。
 *
 * [ACCOUNT_SERVICE] 是目标方案（待账号服务接口）；[RELAY_PROBE] 是过渡方案：
 * 经中转探测 Flux 后端的 `/health`。
 */
enum class PresenceSource {
    ACCOUNT_SERVICE,
    RELAY_PROBE,
}
