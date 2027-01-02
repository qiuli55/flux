package top.qiuli55.flux.mobile.core.model

import java.time.Instant

/**
 * 消息领域模型（05 第 2.5 节）。
 *
 * FE-04 基线只落最小字段；[MessagePayload] 的全部类型与附件合并规则在后续段补。
 */
data class Message(
    /** 本地：每条消息都有，服务端消息首次缓存时生成。 */
    val localId: LocalId,
    /** 服务端 id；未发出的本地消息为 null。 */
    val serverId: MessageId?,
    /** 新对话首条消息在任务创建前为 null。 */
    val taskId: TaskId?,
    /** 服务端 seq；本地消息排在所有服务端消息之后。 */
    val seq: Int?,
    val role: Role,
    val kind: Known<MessageKind>,
    /** 已打码正文。 */
    val content: String,
    val payload: MessagePayload?,
    val createdAt: Instant,
    /** 本地：仅用户消息的发送状态（03 第 4 节）。 */
    val sendState: SendState?,
    /** 本地生成，随发送请求提交。 */
    val clientMessageId: ClientMessageId?,
    /** 本地：发送操作记录（05 第 9 节）。 */
    val operationId: OperationId?,
    /** 本地：发送时的执行设置（03 第 4.5 节）。 */
    val executionSnapshot: ExecutionSelection?,
)

enum class Role {
    USER,
    ASSISTANT,
}

/** 服务端消息类型（04 第 6.6 节）；未知值由 [Known.Unknown] 承载。 */
enum class MessageKind {
    TEXT,
    ATTACHMENTS,
    SUMMARY,
    HANDOFF,
    RUN_FINISHED,
    RUN_RETRY,
    ARTIFACT_CARD,
    DESIGN_CARD,
    FILE_CARD,
    DECISION,
    DECISION_AUTO,
    DECISION_RESULT,
    CONFIRMATION,
    PLAN_CARD,
    SECURE_INPUT,
    SECURE_INPUT_RESULT,
    SUBTASK_CARD,
}

/** 本地发送状态（03 第 4 节）。 */
enum class SendState {
    UPLOADING,
    QUEUED,
    SENDING,
    SENT,
    FAILED,
    UNKNOWN,
    VERIFYING,
    BLOCKED_BY_PREVIOUS,
}

/**
 * 消息结构化载荷。
 *
 * FE-04 基线只保留「原样保存、不解释」的兜底类型；具体卡片类型在 FE-07 补齐，
 * 届时新增子类型不改变 [Message.payload] 的存储方式（数据库存 JSON）。
 */
sealed interface MessagePayload {
    /** 其他类型原样保存，不解释。 */
    data class Raw(val json: String) : MessagePayload
}
