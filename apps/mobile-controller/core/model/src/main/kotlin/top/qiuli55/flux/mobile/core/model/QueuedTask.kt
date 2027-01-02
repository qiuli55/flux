package top.qiuli55.flux.mobile.core.model

import java.time.Instant

/**
 * 账号服务排队中的任务（docs/ENGINEERING.md 5.2.7）。
 *
 * 权威状态在账号服务；本地 `queued_tasks` 表只是镜像缓存。
 */
data class QueuedTask(
    val queueId: String,
    val kind: Known<QueuedTaskKind>,
    val state: Known<QueuedTaskState>,
    /** 电脑取走后对应的对话 ID。 */
    val taskId: String?,
    val title: String,
    /** 与发送消息同一幂等键，电脑侧去重。 */
    val clientMessageId: ClientMessageId?,
    val createdAt: Instant,
    val updatedAt: Instant,
)

/** 排队任务类型；服务端新增类型时由 [Known.Unknown] 承载。 */
enum class QueuedTaskKind {
    SEND_MESSAGE,
    NEW_THREAD,
    ASSISTANT_MESSAGE,
    ORGANIZE,
    EXTRACT_TO_CREATION,
}

/** 排队任务状态。 */
enum class QueuedTaskState {
    QUEUED,
    DISPATCHED,
    RUNNING,
    DONE,
    FAILED,
    CANCELLED,
}

/**
 * 入队请求。
 *
 * `payloadJson` 是重放所需的请求体（不含令牌与密钥明文）；账号服务方案未定，
 * 字段先按本地待发送队列的最小需要定义。
 */
data class QueuedTaskRequest(
    val kind: QueuedTaskKind,
    val title: String,
    val clientMessageId: ClientMessageId? = null,
    val taskId: String? = null,
    val payloadJson: String? = null,
)
