package top.qiuli55.flux.mobile.core.network.dto.task

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import top.qiuli55.flux.mobile.core.network.dto.execution.ExecutionSnapshotDto
import top.qiuli55.flux.mobile.core.network.dto.message.MessageDto
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnum
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnumSerializer

/** 任务状态（04 第 6.1 节）。 */
@Serializable(with = TaskStatusSerializer::class)
sealed interface TaskStatus : KnownEnum {
    data object Pending : TaskStatus {
        override val raw: String = "pending"
    }

    data object Running : TaskStatus {
        override val raw: String = "running"
    }

    data object WaitingForUserDecision : TaskStatus {
        override val raw: String = "waiting_for_user_decision"
    }

    data object Completed : TaskStatus {
        override val raw: String = "completed"
    }

    data object Failed : TaskStatus {
        override val raw: String = "failed"
    }

    data object Cancelled : TaskStatus {
        override val raw: String = "cancelled"
    }

    data class Unknown(override val raw: String) : TaskStatus

    companion object {
        val known: List<TaskStatus> = listOf(
            Pending, Running, WaitingForUserDecision, Completed, Failed, Cancelled,
        )
    }
}

object TaskStatusSerializer : KSerializer<TaskStatus> by KnownEnumSerializer(
    knownValues = TaskStatus.known,
    unknownFactory = { TaskStatus.Unknown(it) },
    descriptorName = "dto.task.TaskStatus",
)

/** 任务活跃度（04 第 6.1 节扩展字段、03 第 1.5 节）。 */
@Serializable(with = TaskLivenessSerializer::class)
sealed interface TaskLiveness : KnownEnum {
    data object Active : TaskLiveness {
        override val raw: String = "active"
    }

    data object PossiblyStalled : TaskLiveness {
        override val raw: String = "possibly_stalled"
    }

    data object Stopping : TaskLiveness {
        override val raw: String = "stopping"
    }

    data object Idle : TaskLiveness {
        override val raw: String = "idle"
    }

    data class Unknown(override val raw: String) : TaskLiveness

    companion object {
        val known: List<TaskLiveness> = listOf(Active, PossiblyStalled, Stopping, Idle)
    }
}

object TaskLivenessSerializer : KSerializer<TaskLiveness> by KnownEnumSerializer(
    knownValues = TaskLiveness.known,
    unknownFactory = { TaskLiveness.Unknown(it) },
    descriptorName = "dto.task.TaskLiveness",
)

/** 对话来源（04 第 6.1 节）。 */
@Serializable(with = TaskOriginSerializer::class)
sealed interface TaskOrigin : KnownEnum {
    data object Chat : TaskOrigin {
        override val raw: String = "chat"
    }

    data object Assistant : TaskOrigin {
        override val raw: String = "assistant"
    }

    data class Unknown(override val raw: String) : TaskOrigin

    companion object {
        val known: List<TaskOrigin> = listOf(Chat, Assistant)
    }
}

object TaskOriginSerializer : KSerializer<TaskOrigin> by KnownEnumSerializer(
    knownValues = TaskOrigin.known,
    unknownFactory = { TaskOrigin.Unknown(it) },
    descriptorName = "dto.task.TaskOrigin",
)

/**
 * 任务投影（04 第 6.1 节，含待新增扩展字段）。
 *
 * 未使用字段（`result`、`confirmation`、`decisions` 等）保留为 [JsonElement]，
 * 避免本段过早定义审批类模型。
 */
@Serializable
data class TaskDto(
    val id: String = "",
    val description: String = "",
    val status: TaskStatus = TaskStatus.Unknown(""),
    val priority: Int = 100,
    @SerialName("agent_id") val agentId: String? = null,
    @SerialName("project_id") val projectId: String? = null,
    val result: JsonElement? = null,
    @SerialName("created_at") val createdAt: String? = null,
    @SerialName("decision_mode") val decisionMode: String = "auto",
    @SerialName("permission_mode") val permissionMode: String = "normal",
    val confirmation: JsonElement? = null,
    val decisions: List<JsonElement> = emptyList(),
    @SerialName("pending_decision") val pendingDecision: JsonElement? = null,
    @SerialName("run_id") val runId: String? = null,
    val model: String? = null,
    @SerialName("api_key_id") val apiKeyId: String? = null,
    @SerialName("pending_agent_id") val pendingAgentId: String? = null,
    val origin: TaskOrigin = TaskOrigin.Unknown(""),
    // ---- 待新增（提议）的扩展字段 ----
    val title: String? = null,
    @SerialName("updated_at") val updatedAt: String? = null,
    @SerialName("last_message_preview") val lastMessagePreview: String? = null,
    val liveness: TaskLiveness? = null,
    @SerialName("state_version") val stateVersion: Long? = null,
    @SerialName("run_status") val runStatus: String? = null,
    @SerialName("last_progress_at") val lastProgressAt: String? = null,
    val execution: ExecutionSnapshotDto? = null,
    @SerialName("pending_execution") val pendingExecution: ExecutionSnapshotDto? = null,
    @SerialName("device_id") val deviceId: String? = null,
)

/** 新建对话请求（04 第 6.3 节 + 6.5 扩展）。 */
@Serializable
data class CreateTaskRequestDto(
    val description: String,
    @SerialName("agent_id") val agentId: String? = null,
    val model: String? = null,
    @SerialName("key_id") val keyId: String? = null,
    @SerialName("attachment_ids") val attachmentIds: List<String> = emptyList(),
    val origin: TaskOrigin = TaskOrigin.Chat,
    val summary: String? = null,
    @SerialName("summary_from") val summaryFrom: String? = null,
    val start: Boolean = true,
    /** 发送消息类端点必需，与 Idempotency-Key 同值。 */
    @SerialName("client_message_id") val clientMessageId: String? = null,
    val execution: ExecutionSnapshotDto? = null,
)

/** 发送消息请求（04 第 6.5 节 + 扩展）。 */
@Serializable
data class SendMessageRequestDto(
    val content: String? = null,
    @SerialName("attachment_ids") val attachmentIds: List<String> = emptyList(),
    @SerialName("client_message_id") val clientMessageId: String,
    val execution: ExecutionSnapshotDto? = null,
)

/** 终态续写请求（04 第 6.5 节 + 扩展）。 */
@Serializable
data class ContinueRequestDto(
    val content: String? = null,
    @SerialName("attachment_ids") val attachmentIds: List<String> = emptyList(),
    @SerialName("client_message_id") val clientMessageId: String,
    val execution: ExecutionSnapshotDto? = null,
)

/** 开始一轮请求（04 第 6.5 节）；不携带用户消息。 */
@Serializable
data class StartTaskRequestDto(
    val confirmation: JsonElement? = null,
)

/** 发送/续写响应：`{task, messages}`。 */
@Serializable
data class TaskMutationResponseDto(
    val task: TaskDto? = null,
    val messages: List<MessageDto> = emptyList(),
)

/** 开始一轮响应：`{task, run, message}`。 */
@Serializable
data class TaskStartResponseDto(
    val task: TaskDto? = null,
    val run: JsonElement? = null,
    val message: MessageDto? = null,
)
