package top.qiuli55.flux.mobile.core.network.dto.queue

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnum
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnumSerializer

/**
 * 排队任务（ENGINEERING 5.2.7）。
 *
 * 接口为占位，状态 PENDING_ACCOUNT_SERVICE；DTO 字段先按约定写好。
 */
@Serializable(with = QueuedTaskKindSerializer::class)
sealed interface QueuedTaskKind : KnownEnum {
    data object SendMessage : QueuedTaskKind {
        override val raw: String = "send_message"
    }

    data object NewThread : QueuedTaskKind {
        override val raw: String = "new_thread"
    }

    data object AssistantMessage : QueuedTaskKind {
        override val raw: String = "assistant_message"
    }

    data object Organize : QueuedTaskKind {
        override val raw: String = "organize"
    }

    data object ExtractToCreation : QueuedTaskKind {
        override val raw: String = "extract_to_creation"
    }

    data class Unknown(override val raw: String) : QueuedTaskKind

    companion object {
        val known: List<QueuedTaskKind> = listOf(
            SendMessage, NewThread, AssistantMessage, Organize, ExtractToCreation,
        )
    }
}

object QueuedTaskKindSerializer : KSerializer<QueuedTaskKind> by KnownEnumSerializer(
    knownValues = QueuedTaskKind.known,
    unknownFactory = { QueuedTaskKind.Unknown(it) },
    descriptorName = "dto.queue.QueuedTaskKind",
)

/** 排队任务状态（5.2.7）。 */
@Serializable(with = QueuedTaskStateSerializer::class)
sealed interface QueuedTaskState : KnownEnum {
    data object Queued : QueuedTaskState {
        override val raw: String = "queued"
    }

    data object Dispatched : QueuedTaskState {
        override val raw: String = "dispatched"
    }

    data object Running : QueuedTaskState {
        override val raw: String = "running"
    }

    data object Done : QueuedTaskState {
        override val raw: String = "done"
    }

    data object Failed : QueuedTaskState {
        override val raw: String = "failed"
    }

    data object Cancelled : QueuedTaskState {
        override val raw: String = "cancelled"
    }

    data class Unknown(override val raw: String) : QueuedTaskState

    companion object {
        val known: List<QueuedTaskState> = listOf(
            Queued, Dispatched, Running, Done, Failed, Cancelled,
        )
    }
}

object QueuedTaskStateSerializer : KSerializer<QueuedTaskState> by KnownEnumSerializer(
    knownValues = QueuedTaskState.known,
    unknownFactory = { QueuedTaskState.Unknown(it) },
    descriptorName = "dto.queue.QueuedTaskState",
)

/** 5.2.7 的 QueuedTask 协议字段。 */
@Serializable
data class QueuedTaskDto(
    @SerialName("queue_id") val queueId: String = "",
    val kind: QueuedTaskKind = QueuedTaskKind.Unknown(""),
    val state: QueuedTaskState = QueuedTaskState.Unknown(""),
    @SerialName("task_id") val taskId: String? = null,
    val title: String = "",
    @SerialName("client_message_id") val clientMessageId: String? = null,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("updated_at") val updatedAt: String? = null,
)

/** 入队请求占位；字段待账号服务方案定稿。 */
@Serializable
data class QueueEnqueueRequestDto(
    val kind: QueuedTaskKind,
    val title: String? = null,
    @SerialName("client_message_id") val clientMessageId: String? = null,
    val payload: JsonElement? = null,
)
