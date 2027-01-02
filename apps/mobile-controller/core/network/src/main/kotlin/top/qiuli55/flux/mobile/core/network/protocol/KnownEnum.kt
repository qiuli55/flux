package top.qiuli55.flux.mobile.core.network.protocol

import kotlinx.serialization.KSerializer
import kotlinx.serialization.descriptors.PrimitiveKind
import kotlinx.serialization.descriptors.PrimitiveSerialDescriptor
import kotlinx.serialization.descriptors.SerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder

/**
 * 服务端枚举的统一表示：已知值 + `Unknown(raw)`（04 第 18.1 节）。
 *
 * 实现方通常是 `sealed interface`，每个已知值是 `data object`，
 * 未知值统一落到 `data class Unknown(override val raw: String)`。
 */
interface KnownEnum {
    /** 服务端原始字符串。 */
    val raw: String
}

/**
 * 把 [KnownEnum] 按字符串序列化；未知值交给 [unknownFactory]。
 *
 * @param knownValues 已知值列表，顺序不重要。
 * @param unknownFactory 构造 `Unknown(raw)`。
 * @param descriptorName 描述符名称，需在进程内唯一。
 */
class KnownEnumSerializer<T : KnownEnum>(
    private val knownValues: List<T>,
    private val unknownFactory: (String) -> T,
    descriptorName: String,
) : KSerializer<T> {

    override val descriptor: SerialDescriptor =
        PrimitiveSerialDescriptor(descriptorName, PrimitiveKind.STRING)

    override fun serialize(encoder: Encoder, value: T) {
        encoder.encodeString(value.raw)
    }

    override fun deserialize(decoder: Decoder): T {
        val raw = decoder.decodeString()
        return knownValues.firstOrNull { it.raw == raw } ?: unknownFactory(raw)
    }
}
