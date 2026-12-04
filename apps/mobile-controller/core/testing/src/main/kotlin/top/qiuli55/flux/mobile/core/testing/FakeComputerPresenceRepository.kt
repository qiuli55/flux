package top.qiuli55.flux.mobile.core.testing

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import top.qiuli55.flux.mobile.core.data.presence.ComputerPresenceRepository
import top.qiuli55.flux.mobile.core.model.ComputerPresence
import top.qiuli55.flux.mobile.core.model.Outcome
import top.qiuli55.flux.mobile.core.model.PresenceSource
import top.qiuli55.flux.mobile.core.model.PresenceState

/**
 * `ComputerPresenceRepository` 的假实现（docs/ENGINEERING.md 5.2.7）。
 *
 * 功能包用它在接口/账号服务就绪前并行开发：默认 [PresenceState.UNKNOWN]，
 * 测试里可用 [setPresence] 或预设 [refreshResult] 驱动分支。
 */
class FakeComputerPresenceRepository(
    initial: ComputerPresence = ComputerPresence(
        deviceId = null,
        state = PresenceState.UNKNOWN,
        lastSeenAt = null,
        source = PresenceSource.ACCOUNT_SERVICE,
    ),
) : ComputerPresenceRepository {

    private val presence = MutableStateFlow(initial)

    /** 非 null 时 [refresh] 直接返回它，便于模拟失败。 */
    var refreshResult: Outcome<ComputerPresence>? = null

    override fun observe(): Flow<ComputerPresence> = presence.asStateFlow()

    override suspend fun refresh(): Outcome<ComputerPresence> =
        refreshResult ?: Outcome.Success(presence.value)

    fun setPresence(value: ComputerPresence) {
        presence.value = value
    }
}
