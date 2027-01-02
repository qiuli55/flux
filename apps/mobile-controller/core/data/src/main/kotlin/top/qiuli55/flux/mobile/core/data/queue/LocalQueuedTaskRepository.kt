package top.qiuli55.flux.mobile.core.data.queue

import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import top.qiuli55.flux.mobile.core.database.dao.PendingOperationDao
import top.qiuli55.flux.mobile.core.database.entity.PendingOperationEntity
import top.qiuli55.flux.mobile.core.model.ClientMessageId
import top.qiuli55.flux.mobile.core.model.Known
import top.qiuli55.flux.mobile.core.model.Outcome
import top.qiuli55.flux.mobile.core.model.QueuedTask
import top.qiuli55.flux.mobile.core.model.QueuedTaskKind
import top.qiuli55.flux.mobile.core.model.QueuedTaskRequest
import top.qiuli55.flux.mobile.core.model.QueuedTaskState

/**
 * 账号服务队列未就绪时的本地实现（docs/ENGINEERING.md 5.2.7 第 5 条）。
 *
 * 只做两件事：
 *   1. 把本地 `pending_operations` 中「待发送消息」映射成队列视图；
 *   2. 取消仍在本地的项（`queued` / `blocked`）。
 *
 * 不提供跨设备队列，[enqueue] 直接返回「待账号服务方案」失败；账号服务接口就绪后
 * 由 `:app` 换成真实实现。
 */
class LocalQueuedTaskRepository(
    private val pendingOperationDao: PendingOperationDao,
    private val nowMillis: () -> Long = System::currentTimeMillis,
) : QueuedTaskRepository {

    override fun observeQueue(): Flow<List<QueuedTask>> =
        pendingOperationDao.observePendingMessages().map { operations ->
            operations.map(::toQueuedTask)
        }

    override fun observe(queueId: String): Flow<QueuedTask?> =
        observeQueue().map { tasks -> tasks.firstOrNull { it.queueId == queueId } }

    override suspend fun enqueue(request: QueuedTaskRequest): Outcome<QueuedTask> =
        Outcome.Failure(
            "账号服务排队接口未就绪（待账号服务方案）；本地实现只显示 pending_operations 中待发送的消息",
        )

    override suspend fun cancel(queueId: String): Outcome<Unit> {
        val operation = pendingOperationDao.getById(queueId)
            ?: return Outcome.Failure("队列项不存在或已清理")

        return when (operation.state) {
            PendingOperationStates.QUEUED, PendingOperationStates.BLOCKED -> {
                pendingOperationDao.updateState(
                    operationId = queueId,
                    state = PendingOperationStates.CANCELLED,
                    updatedAt = nowMillis(),
                )
                Outcome.Success(Unit)
            }
            PendingOperationStates.CANCELLED -> Outcome.Success(Unit)
            PendingOperationStates.IN_FLIGHT, PendingOperationStates.UNKNOWN ->
                Outcome.Failure("已开始执行，去对话里停止")
            PendingOperationStates.SUCCEEDED -> Outcome.Failure("任务已完成，无法取消")
            PendingOperationStates.FAILED -> Outcome.Failure("任务已失败，无法取消")
            else -> Outcome.Failure("当前状态不可取消：${operation.state}")
        }
    }

    private fun toQueuedTask(operation: PendingOperationEntity): QueuedTask {
        val kind = Known.of(operation.kind, PendingKindMapping::toQueuedTaskKind)
            ?: Known.Unknown(operation.kind)
        return QueuedTask(
            queueId = operation.operationId,
            kind = kind,
            state = Known.Value(PendingKindMapping.toQueuedTaskState(operation.state)),
            taskId = operation.targetKey
                ?.takeIf { it.startsWith("task:") }
                ?.removePrefix("task:")
                ?.takeIf { it.isNotBlank() },
            title = QueuedTaskPreview.title(operation),
            clientMessageId = QueuedTaskPreview.clientMessageId(operation.requestJson),
            createdAt = Instant.ofEpochMilli(operation.createdAt),
            updatedAt = Instant.ofEpochMilli(operation.updatedAt),
        )
    }
}

/** `pending_operations.state` 的字符串常量（05 第 3.7、9.2 节）。 */
internal object PendingOperationStates {
    const val QUEUED = "queued"
    const val BLOCKED = "blocked"
    const val IN_FLIGHT = "in_flight"
    const val SUCCEEDED = "succeeded"
    const val FAILED = "failed"
    const val UNKNOWN = "unknown"
    const val CANCELLED = "cancelled"
}

/** `pending_operations.kind` → [QueuedTaskKind]。 */
internal object PendingKindMapping {
    fun toQueuedTaskKind(kind: String): QueuedTaskKind? = when (kind) {
        "create_task" -> QueuedTaskKind.NEW_THREAD
        "send_message", "continue", "resume" -> QueuedTaskKind.SEND_MESSAGE
        "organize" -> QueuedTaskKind.ORGANIZE
        "extract" -> QueuedTaskKind.EXTRACT_TO_CREATION
        else -> null
    }

    fun toQueuedTaskState(state: String): QueuedTaskState = when (state) {
        PendingOperationStates.QUEUED, PendingOperationStates.BLOCKED -> QueuedTaskState.QUEUED
        PendingOperationStates.IN_FLIGHT, PendingOperationStates.UNKNOWN -> QueuedTaskState.DISPATCHED
        PendingOperationStates.SUCCEEDED -> QueuedTaskState.DONE
        PendingOperationStates.FAILED -> QueuedTaskState.FAILED
        PendingOperationStates.CANCELLED -> QueuedTaskState.CANCELLED
        else -> QueuedTaskState.QUEUED
    }
}

/**
 * 从 `request_json` 粗略提取展示用标题与幂等键。
 *
 * 账号服务方案确定前不引入 DTO；这里只做正则提取，失败时用 `target_key` 兜底，
 * 不影响队列读写。
 */
internal object QueuedTaskPreview {
    private const val MAX_TITLE_CHARS = 80

    private val titleField = Regex(
        """"(?:title|text|content)"\s*:\s*"((?:\\.|[^"\\])*)"""",
    )
    private val clientMessageIdField = Regex(
        """"client_message_id"\s*:\s*"([^"]+)"""",
    )

    fun title(operation: PendingOperationEntity): String {
        val extracted = titleField.find(operation.requestJson)
            ?.groupValues
            ?.getOrNull(1)
            ?.let(::unescape)
            ?.trim()
            ?.takeIf { it.isNotEmpty() }
        return extracted?.take(MAX_TITLE_CHARS)
            ?: operation.targetKey
            ?: "待发送消息"
    }

    fun clientMessageId(requestJson: String): ClientMessageId? =
        clientMessageIdField.find(requestJson)
            ?.groupValues
            ?.getOrNull(1)
            ?.takeIf { it.isNotBlank() }
            ?.let(::ClientMessageId)

    private fun unescape(value: String): String = buildString(value.length) {
        var index = 0
        while (index < value.length) {
            val char = value[index]
            if (char == '\\' && index + 1 < value.length) {
                when (value[index + 1]) {
                    'n' -> append('\n')
                    'r' -> append('\r')
                    't' -> append('\t')
                    '\\' -> append('\\')
                    '"' -> append('"')
                    else -> append(value[index + 1])
                }
                index += 2
            } else {
                append(char)
                index++
            }
        }
    }.replace('\n', ' ').replace('\r', ' ')
}
