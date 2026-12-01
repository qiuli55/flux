package top.qiuli55.flux.mobile.core.network.dto.presence

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnum
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnumSerializer

/**
 * 电脑在线状态（ENGINEERING 5.2.7）。
 *
 * 接口为占位，状态 PENDING_ACCOUNT_SERVICE；DTO 字段先按约定写好。
 */
@Serializable(with = PresenceStateSerializer::class)
sealed interface PresenceState : KnownEnum {
    data object Online : PresenceState {
        override val raw: String = "online"
    }

    data object Offline : PresenceState {
        override val raw: String = "offline"
    }

    /** 服务端明确返回 unknown（网络不通、接口未就绪）。 */
    data object UnknownState : PresenceState {
        override val raw: String = "unknown"
    }

    data class Unknown(override val raw: String) : PresenceState

    companion object {
        val known: List<PresenceState> = listOf(Online, Offline, UnknownState)
    }
}

object PresenceStateSerializer : KSerializer<PresenceState> by KnownEnumSerializer(
    knownValues = PresenceState.known,
    unknownFactory = { PresenceState.Unknown(it) },
    descriptorName = "dto.presence.PresenceState",
)

/** 在线状态来源：账号服务（目标）或经中转探测（过渡）。 */
@Serializable(with = PresenceSourceSerializer::class)
sealed interface PresenceSource : KnownEnum {
    data object AccountService : PresenceSource {
        override val raw: String = "account_service"
    }

    data object RelayProbe : PresenceSource {
        override val raw: String = "relay_probe"
    }

    data class Unknown(override val raw: String) : PresenceSource

    companion object {
        val known: List<PresenceSource> = listOf(AccountService, RelayProbe)
    }
}

object PresenceSourceSerializer : KSerializer<PresenceSource> by KnownEnumSerializer(
    knownValues = PresenceSource.known,
    unknownFactory = { PresenceSource.Unknown(it) },
    descriptorName = "dto.presence.PresenceSource",
)

/** 5.2.7 的 ComputerPresence 协议字段。 */
@Serializable
data class ComputerPresenceDto(
    @SerialName("device_id") val deviceId: String? = null,
    val state: PresenceState = PresenceState.UnknownState,
    @SerialName("last_seen_at") val lastSeenAt: String? = null,
    val source: PresenceSource? = null,
)
