package top.qiuli55.flux.mobile.core.model

import java.time.Instant

/**
 * 对话（普通单聊与助理对话）的领域模型（05 第 2.4 节）。
 *
 * FE-04 基线只落最小字段；转写规则、读取模式与合并策略在后续段补。
 */
data class Conversation(
    val taskId: TaskId,
    val deviceId: DeviceId,
    val origin: ConversationOrigin,
    /** 服务端 title；缺失时由调用方用 description 截断 24 字。 */
    val title: String,
    val description: String,
    val status: Known<TaskStatus>,
    /** 服务端 liveness（待新增）；null 表示服务端未提供。 */
    val liveness: Known<Liveness>?,
    val stateVersion: Long?,
    val runId: String?,
    val runStatus: Known<RunStatus>?,
    val lastProgressAt: Instant?,
    /** 服务端当前生效的执行设置。 */
    val execution: ExecutionSelection?,
    /** 服务端已排队、下一轮生效的执行设置。 */
    val pendingExecution: ExecutionSelection?,
    val lastMessagePreview: String?,
    val createdAt: Instant,
    /** 缺失时用 [createdAt]。 */
    val updatedAt: Instant,
    /** 本地：最近一次从服务端取得的时间。 */
    val fetchedAt: Instant,
    /** 本地：最近一次读取状态失败的时间（03 第 1.4 节）。 */
    val stateCheckFailedAt: Instant?,
)

/** 对话来源。首版只做 1 对 1，不暴露群聊。 */
enum class ConversationOrigin {
    CHAT,
    ASSISTANT_MAIN,
    ASSISTANT_PROJECT,
}

/** 服务端 tasks.status。 */
enum class TaskStatus {
    PENDING,
    RUNNING,
    WAITING_FOR_USER_DECISION,
    COMPLETED,
    FAILED,
    CANCELLED,
}

/** 服务端 liveness（待新增）。客户端不根据本机时间推断 POSSIBLY_STALLED（03 第 1.5 节）。 */
enum class Liveness {
    ACTIVE,
    POSSIBLY_STALLED,
    STOPPING,
    IDLE,
}

/** 服务端 run 状态。 */
enum class RunStatus {
    QUEUED,
    PENDING,
    STARTING,
    RUNNING,
    CANCELLING,
    COMPLETED,
    CANCELLED,
    FAILED,
    TIMEOUT,
    INTERRUPTED,
}

/** 界面使用的产品状态，由 [productState] 计算，不持久化。 */
enum class ConversationState {
    DRAFT,
    IDLE,
    RUNNING,
    STOPPING,
    POSSIBLY_STALLED,
    COMPLETED,
    STOPPED,
    FAILED,
    STATE_UNKNOWN,
}

/**
 * 计算界面产品状态（05 第 2.4 节）。
 *
 * **占位实现**：本段只落可用的最小优先级；完整判定表与时间窗由 FE-07 按 03 第 1.3 节补齐，
 * 补时保持本函数为纯函数并补每一行的单测。
 */
@Suppress("UNUSED_PARAMETER")
fun Conversation.productState(
    now: Instant = Instant.EPOCH,
    online: Boolean = true,
): ConversationState {
    val statusValue = status.valueOrNull() ?: return ConversationState.STATE_UNKNOWN
    val livenessValue = liveness?.valueOrNull()
    val runStatusValue = runStatus?.valueOrNull()

    return when {
        livenessValue == Liveness.POSSIBLY_STALLED -> ConversationState.POSSIBLY_STALLED
        livenessValue == Liveness.STOPPING || runStatusValue == RunStatus.CANCELLING ->
            ConversationState.STOPPING
        statusValue == TaskStatus.RUNNING ||
            runStatusValue in setOf(
                RunStatus.QUEUED,
                RunStatus.PENDING,
                RunStatus.STARTING,
                RunStatus.RUNNING,
            ) -> ConversationState.RUNNING
        statusValue == TaskStatus.COMPLETED -> ConversationState.COMPLETED
        statusValue == TaskStatus.CANCELLED -> ConversationState.STOPPED
        statusValue == TaskStatus.FAILED -> ConversationState.FAILED
        else -> ConversationState.IDLE
    }
}
