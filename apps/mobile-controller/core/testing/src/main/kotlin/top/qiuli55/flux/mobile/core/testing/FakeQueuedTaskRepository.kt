package top.qiuli55.flux.mobile.core.testing

import java.time.Instant
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.map
import top.qiuli55.flux.mobile.core.data.queue.QueuedTaskRepository
import top.qiuli55.flux.mobile.core.model.Known
import top.qiuli55.flux.mobile.core.model.Outcome
import top.qiuli55.flux.mobile.core.model.QueuedTask
import top.qiuli55.flux.mobile.core.model.QueuedTaskRequest
import top.qiuli55.flux.mobile.core.model.QueuedTaskState

/**
 * `QueuedTaskRepository` 的假实现（docs/ENGINEERING.md 5.2.7）。
 *
 * 默认行为：入队即加入内存列表；取消即移除。可用 [enqueueResult]、[cancelResult]
 * 预设失败分支。
 */
class FakeQueuedTaskRepository(
    initial: List<QueuedTask> = emptyList(),
) : QueuedTaskRepository {

    private val queue = MutableStateFlow(initial)
    private var sequence = initial.size

    var enqueueResult: Outcome<QueuedTask>? = null
    var cancelResult: Outcome<Unit>? = null

    /** 最近一次入队请求，便于断言。 */
    var lastEnqueued: QueuedTaskRequest? = null
        private set

    /** 最近一次取消的 queueId，便于断言。 */
    var lastCancelled: String? = null
        private set

    override fun observeQueue(): Flow<List<QueuedTask>> = queue.asStateFlow()

    override fun observe(queueId: String): Flow<QueuedTask?> =
        queue.map { tasks -> tasks.firstOrNull { it.queueId == queueId } }

    override suspend fun enqueue(request: QueuedTaskRequest): Outcome<QueuedTask> {
        lastEnqueued = request
        enqueueResult?.let { return it }
        sequence += 1
        val now = Instant.EPOCH
        val task = QueuedTask(
            queueId = "fake-$sequence",
            kind = Known.Value(request.kind),
            state = Known.Value(QueuedTaskState.QUEUED),
            taskId = request.taskId,
            title = request.title,
            clientMessageId = request.clientMessageId,
            createdAt = now,
            updatedAt = now,
        )
        queue.value = queue.value + task
        return Outcome.Success(task)
    }

    override suspend fun cancel(queueId: String): Outcome<Unit> {
        lastCancelled = queueId
        cancelResult?.let { return it }
        queue.value = queue.value.filterNot { it.queueId == queueId }
        return Outcome.Success(Unit)
    }

    fun setQueue(tasks: List<QueuedTask>) {
        queue.value = tasks
    }
}
