package top.qiuli55.flux.mobile.core.network.dto.device

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnum
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnumSerializer

/** 设备在线状态（04 第 3.4 节）。 */
@Serializable(with = DeviceStatusSerializer::class)
sealed interface DeviceStatus : KnownEnum {
    data object Online : DeviceStatus {
        override val raw: String = "online"
    }

    data object Offline : DeviceStatus {
        override val raw: String = "offline"
    }

    data class Unknown(override val raw: String) : DeviceStatus

    companion object {
        val known: List<DeviceStatus> = listOf(Online, Offline)
    }
}

object DeviceStatusSerializer : KSerializer<DeviceStatus> by KnownEnumSerializer(
    knownValues = DeviceStatus.known,
    unknownFactory = { DeviceStatus.Unknown(it) },
    descriptorName = "dto.device.DeviceStatus",
)

/** 设备平台（04 第 3.4 节）。 */
@Serializable(with = DevicePlatformSerializer::class)
sealed interface DevicePlatform : KnownEnum {
    data object Windows : DevicePlatform {
        override val raw: String = "windows"
    }

    data object Linux : DevicePlatform {
        override val raw: String = "linux"
    }

    data object Server : DevicePlatform {
        override val raw: String = "server"
    }

    data object Android : DevicePlatform {
        override val raw: String = "android"
    }

    data class Unknown(override val raw: String) : DevicePlatform

    companion object {
        val known: List<DevicePlatform> = listOf(Windows, Linux, Server, Android)
    }
}

object DevicePlatformSerializer : KSerializer<DevicePlatform> by KnownEnumSerializer(
    knownValues = DevicePlatform.known,
    unknownFactory = { DevicePlatform.Unknown(it) },
    descriptorName = "dto.device.DevicePlatform",
)

/** 3.4 设备列表的一项（非信封数组）。 */
@Serializable
data class DeviceDto(
    @SerialName("device_id") val deviceId: String = "",
    val name: String = "",
    val platform: DevicePlatform = DevicePlatform.Unknown(""),
    val version: String? = null,
    val status: DeviceStatus = DeviceStatus.Unknown(""),
    @SerialName("last_seen_at") val lastSeenAt: String? = null,
)
