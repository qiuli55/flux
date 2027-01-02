package top.qiuli55.flux.mobile.core.network.dto.message

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnum
import top.qiuli55.flux.mobile.core.network.protocol.KnownEnumSerializer

/** 消息角色（04 第 6.6 节）。 */
@Serializable(with = MessageRoleSerializer::class)
sealed interface MessageRole : KnownEnum {
    data object User : MessageRole {
        override val raw: String = "user"
    }

    data object Assistant : MessageRole {
        override val raw: String = "assistant"
    }

    data class Unknown(override val raw: String) : MessageRole

    companion object {
        val known: List<MessageRole> = listOf(User, Assistant)
    }
}

object MessageRoleSerializer : KSerializer<MessageRole> by KnownEnumSerializer(
    knownValues = MessageRole.known,
    unknownFactory = { MessageRole.Unknown(it) },
    descriptorName = "dto.message.MessageRole",
)

/** 消息种类（04 第 6.6 节）；未知种类按 text 渲染。 */
@Serializable(with = MessageKindSerializer::class)
sealed interface MessageKind : KnownEnum {
    data object Text : MessageKind {
        override val raw: String = "text"
    }

    data object Attachments : MessageKind {
        override val raw: String = "attachments"
    }

    data object Summary : MessageKind {
        override val raw: String = "summary"
    }

    data object Handoff : MessageKind {
        override val raw: String = "handoff"
    }

    data object RunFinished : MessageKind {
        override val raw: String = "run_finished"
    }

    data object RunRetry : MessageKind {
        override val raw: String = "run_retry"
    }

    data object ArtifactCard : MessageKind {
        override val raw: String = "artifact_card"
    }

    data object DesignCard : MessageKind {
        override val raw: String = "design_card"
    }

    data object FileCard : MessageKind {
        override val raw: String = "file_card"
    }

    data object Decision : MessageKind {
        override val raw: String = "decision"
    }

    data object DecisionAuto : MessageKind {
        override val raw: String = "decision_auto"
    }

    data object DecisionResult : MessageKind {
        override val raw: String = "decision_result"
    }

    data object Confirmation : MessageKind {
        override val raw: String = "confirmation"
    }

    data object PlanCard : MessageKind {
        override val raw: String = "plan_card"
    }

    data object SecureInput : MessageKind {
        override val raw: String = "secure_input"
    }

    data object SecureInputResult : MessageKind {
        override val raw: String = "secure_input_result"
    }

    data object SubtaskCard : MessageKind {
        override val raw: String = "subtask_card"
    }

    data class Unknown(override val raw: String) : MessageKind

    companion object {
        val known: List<MessageKind> = listOf(
            Text, Attachments, Summary, Handoff, RunFinished, RunRetry,
            ArtifactCard, DesignCard, FileCard, Decision, DecisionAuto, DecisionResult,
            Confirmation, PlanCard, SecureInput, SecureInputResult, SubtaskCard,
        )
    }
}

object MessageKindSerializer : KSerializer<MessageKind> by KnownEnumSerializer(
    knownValues = MessageKind.known,
    unknownFactory = { MessageKind.Unknown(it) },
    descriptorName = "dto.message.MessageKind",
)

/** 消息（04 第 6.6 节）。 */
@Serializable
data class MessageDto(
    val id: String = "",
    @SerialName("task_id") val taskId: String = "",
    val seq: Int = 0,
    val role: MessageRole = MessageRole.Unknown(""),
    val kind: MessageKind = MessageKind.Unknown(""),
    val content: String = "",
    val payload: JsonElement? = null,
    @SerialName("created_at") val createdAt: String? = null,
)

/** SSE / 轮询事件（04 第 6.10 节）。 */
@Serializable
data class TaskEventDto(
    val seq: Int = 0,
    val type: TaskEventType = TaskEventType.Unknown(""),
    val data: JsonElement = JsonObject(emptyMap()),
)

/** 事件类型（04 第 6.10 节）。 */
@Serializable(with = TaskEventTypeSerializer::class)
sealed interface TaskEventType : KnownEnum {
    data object UserMessage : TaskEventType {
        override val raw: String = "user_message"
    }

    data object AssistantStart : TaskEventType {
        override val raw: String = "assistant_start"
    }

    data object AssistantDelta : TaskEventType {
        override val raw: String = "assistant_delta"
    }

    data object AssistantMessage : TaskEventType {
        override val raw: String = "assistant_message"
    }

    data object AssistantError : TaskEventType {
        override val raw: String = "assistant_error"
    }

    data object RunStarted : TaskEventType {
        override val raw: String = "run_started"
    }

    data object RunEvent : TaskEventType {
        override val raw: String = "run_event"
    }

    data object RunStatus : TaskEventType {
        override val raw: String = "run_status"
    }

    data object RunFinished : TaskEventType {
        override val raw: String = "run_finished"
    }

    data object RunRetry : TaskEventType {
        override val raw: String = "run_retry"
    }

    data object AgentSwitchQueued : TaskEventType {
        override val raw: String = "agent_switch_queued"
    }

    data object AgentSwitched : TaskEventType {
        override val raw: String = "agent_switched"
    }

    data object AgentSwitchFailed : TaskEventType {
        override val raw: String = "agent_switch_failed"
    }

    data object PermissionModeChanged : TaskEventType {
        override val raw: String = "permission_mode_changed"
    }

    data object TaskState : TaskEventType {
        override val raw: String = "task_state"
    }

    data object SubtaskUpdated : TaskEventType {
        override val raw: String = "subtask_updated"
    }

    data class Unknown(override val raw: String) : TaskEventType

    companion object {
        val known: List<TaskEventType> = listOf(
            UserMessage, AssistantStart, AssistantDelta, AssistantMessage, AssistantError,
            RunStarted, RunEvent, RunStatus, RunFinished, RunRetry,
            AgentSwitchQueued, AgentSwitched, AgentSwitchFailed, PermissionModeChanged,
            TaskState, SubtaskUpdated,
        )
    }
}

object TaskEventTypeSerializer : KSerializer<TaskEventType> by KnownEnumSerializer(
    knownValues = TaskEventType.known,
    unknownFactory = { TaskEventType.Unknown(it) },
    descriptorName = "dto.message.TaskEventType",
)
