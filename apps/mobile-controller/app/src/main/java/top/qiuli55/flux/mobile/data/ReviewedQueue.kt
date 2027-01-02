package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull

private val removable = setOf("queued", "preparing", "ready", "paused")

internal fun WaitingMessage.canWithdraw(): Boolean =
    seq > 0 && withdrawable && mode in setOf("queue", "soft_priority") && state in removable

internal fun ConversationQueue.canChange(seq: Long?, task: Task): Boolean {
    if (!supported || !task.id.isWorkKey() || task.origin != "chat" ||
        task.modelSource !in setOf(null, "native", "byok") || !task.offerId.isNullOrBlank()
    ) return false
    if (items.any { it.seq <= 0 } || items.distinctBy { it.seq }.size != items.size) return false
    if (seq != null) return items.singleOrNull { it.seq == seq }?.canWithdraw() == true
    // The server also projects held/unknown handoffs as paused but non-withdrawable.
    // A bulk resume must not silently act on those or hidden system jobs.
    return task.status in setOf("completed", "failed", "cancelled") &&
        items.any { it.state == "paused" } && items.all { it.canWithdraw() }
}

/** A server sequence identifies a single item. Resume is queue-wide and needs the reviewed list. */
internal suspend fun FluxApi.changeReviewedQueue(
    task: Task,
    reviewed: ConversationQueue,
    seq: Long?,
    stillCurrent: () -> Boolean = { true },
): String {
    val changed = "队列已变化，请重新查看"
    if (!reviewed.canChange(seq, task) || !stillCurrent()) return changed
    val notSent = "无法核对队列，未发送操作"
    val unknown = "队列结果待确认，请刷新查看"
    // Failed reads are safe to repeat. Once the write starts, a missing receipt
    // is ambiguous. The caller refreshes the queue instead of repeating the write.
    try {
        val latest = if (seq == null) {
            withTimeoutOrNull(8_000) { getTask(task.id) } ?: return notSent
        } else task
        if (latest.id != task.id || latest.runId != task.runId || latest.status != task.status || !stillCurrent()) {
            return changed
        }
        val fresh = withTimeoutOrNull(8_000) { pending(task.id) } ?: return notSent
        if (!fresh.canChange(seq, latest) || !stillCurrent()) return changed
        if (seq == null) {
            if (fresh != reviewed) return changed
        } else if (fresh.items.single { it.seq == seq } != reviewed.items.single { it.seq == seq }) {
            return changed
        }
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        return notSent
    }
    currentCoroutineContext().ensureActive()
    val action = try {
        if (seq == null) resumeQueue(task.id) else withdraw(task.id, seq)
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        return unknown
    }
    val key = if (seq == null) "resumed" else "withdrawn"
    val result = (action as? JsonObject)?.get(key) as? JsonPrimitive
    return when {
        result == null || result.isString || result.booleanOrNull != true -> unknown
        seq == null -> "已恢复队列"
        else -> "已撤回这条消息"
    }
}
