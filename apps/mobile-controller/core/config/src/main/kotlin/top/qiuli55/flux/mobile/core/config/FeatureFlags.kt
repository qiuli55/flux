package top.qiuli55.flux.mobile.core.config

/** 首版四个远程功能开关（05 第 10.3 节）；未下发或关闭时按各 02 交互规格降级。 */
interface FeatureFlags {
    val skills: Boolean
    val requestConnectors: Boolean
    val assistantSpace: Boolean
    val notifications: Boolean

    operator fun get(flag: FeatureFlag): Boolean
}

enum class FeatureFlag {
    SKILLS,
    REQUEST_CONNECTORS,
    ASSISTANT_SPACE,
    NOTIFICATIONS,
}

/** 功能开关的不可变实现；默认全部关闭。 */
data class ClientFeatures(
    override val skills: Boolean = false,
    override val requestConnectors: Boolean = false,
    override val assistantSpace: Boolean = false,
    override val notifications: Boolean = false,
) : FeatureFlags {

    override fun get(flag: FeatureFlag): Boolean = when (flag) {
        FeatureFlag.SKILLS -> skills
        FeatureFlag.REQUEST_CONNECTORS -> requestConnectors
        FeatureFlag.ASSISTANT_SPACE -> assistantSpace
        FeatureFlag.NOTIFICATIONS -> notifications
    }

    companion object {
        /** 接口就绪前全部关闭。 */
        val ALL_OFF = ClientFeatures()
    }
}
