package top.qiuli55.flux.mobile.core.data.presence

import kotlinx.coroutines.flow.Flow
import top.qiuli55.flux.mobile.core.model.ComputerPresence
import top.qiuli55.flux.mobile.core.model.Outcome

/**
 * 当前账号下执行设备（用户电脑）的在线状态。
 *
 * 签名来自 docs/ENGINEERING.md 5.2.7。**来源：待账号服务方案**
 * （`GET /presence` 为占位，接口未就绪前实现用 `PresenceSource.RELAY_PROBE` 过渡）。
 *
 * 归 FE-04（框架），FE-06 共同审。
 */
interface ComputerPresenceRepository {
    /** 当前账号下执行设备的在线状态；多台电脑时按选中设备。 */
    fun observe(): Flow<ComputerPresence>

    suspend fun refresh(): Outcome<ComputerPresence>
}
