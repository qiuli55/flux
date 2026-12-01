package top.qiuli55.flux.mobile.core.network.dto.execution

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnum
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnumSerializer

/** 思考档位：none / low / medium / high，未知值走 Unknown（ENGINEERING 5.2.5）。 */
@Serializable(with = ThinkingLevelSerializer::class)
sealed interface ThinkingLevel : KnownEnum {
    data object None : ThinkingLevel {
        override val raw: String = "none"
    }

    data object Low : ThinkingLevel {
        override val raw: String = "low"
    }

    data object Medium : ThinkingLevel {
        override val raw: String = "medium"
    }

    data object High : ThinkingLevel {
        override val raw: String = "high"
    }

    data class Unknown(override val raw: String) : ThinkingLevel

    companion object {
        val known: List<ThinkingLevel> = listOf(None, Low, Medium, High)
    }
}

object ThinkingLevelSerializer : KSerializer<ThinkingLevel> by KnownEnumSerializer(
    knownValues = ThinkingLevel.known,
    unknownFactory = { ThinkingLevel.Unknown(it) },
    descriptorName = "dto.execution.ThinkingLevel",
)

/** 本轮请求使用的执行设置快照（04 第 6.1、6.5 节扩展字段）。 */
@Serializable
data class ExecutionSnapshotDto(
    /** 产品执行 Agent 键：claude / codex / opencode / cursor / antigravity。 */
    val agent: String? = null,
    /** 来源：账号订阅 `account:*` 或密钥 `key:*`。 */
    @SerialName("source_id") val sourceId: String? = null,
    val model: String? = null,
    val thinking: ThinkingLevel? = null,
)
