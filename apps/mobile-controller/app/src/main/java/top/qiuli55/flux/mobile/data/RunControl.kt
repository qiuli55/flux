package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withTimeoutOrNull

// Never resolve a confirmation against the task's *latest* run. A queued turn may
// have taken over while the user was reading it or the phone was reconnecting.
private val pathKey = Regex("[A-Za-z0-9_-][A-Za-z0-9_.:-]{0,127}")
internal fun String.isWorkKey(): Boolean = matches(pathKey)

internal data class RunTarget(val taskId: String, val runId: String) {
    fun matches(task: Task?): Boolean =
        taskId.isWorkKey() && runId.isWorkKey() && task?.id == taskId && task.runId == runId

    fun matches(run: Run): Boolean = run.taskId == taskId && run.runId == runId

    companion object {
        fun running(task: Task?): RunTarget? {
            val id = task?.runId ?: return null
            if (task.status != "running" || task.origin == "assistant") return null
            return RunTarget(task.id, id).takeIf { it.matches(task) }
        }
    }
}

internal enum class StopResult(val label: String) {
    STOPPED("本轮已停止"),
    FINISHED("本轮已先完成"),
    FAILED("本轮以失败结束，请查看运行记录"),
    CHANGED("任务状态已变化，未发送停止请求"),
    PENDING("正在等待设备确认停止"),
    NOT_SENT("无法核对本轮状态，未发送停止请求"),
    UNKNOWN("停止结果待确认，请刷新查看"),
}

internal fun Task.stopNotice(expectedId: String): String {
    if (id != expectedId) return StopResult.UNKNOWN.label
    return when (val outcome = status.endResult()) {
        StopResult.STOPPED -> "已停止"
        null -> StopResult.UNKNOWN.label
        else -> outcome.label
    }
}

private fun String.endResult(): StopResult? = when (this) {
    "cancelled", "canceled" -> StopResult.STOPPED
    "completed" -> StopResult.FINISHED
    "failed", "timeout", "interrupted" -> StopResult.FAILED
    "cancelling" -> StopResult.PENDING
    else -> null
}

/**
 * Both reads and the single possible write use the same device client.
 * The final path contains the pinned run ID even if the task advances after GET.
 * A lost receipt only authorizes a read, never a task-wide cancel or a POST retry.
 */
internal suspend fun FluxApi.stopReviewedRun(
    target: RunTarget,
    stillCurrent: () -> Boolean,
): StopResult {
    if (!target.taskId.isWorkKey() || !target.runId.isWorkKey() || !stillCurrent()) return StopResult.CHANGED
    try {
        val task = withTimeoutOrNull(8_000) { getTask(target.taskId) } ?: return StopResult.NOT_SENT
        if (!target.matches(task) || !stillCurrent()) return StopResult.CHANGED
        if (RunTarget.running(task) != target) return task.status.endResult() ?: StopResult.CHANGED
        val run = withTimeoutOrNull(8_000) { getRun(target.runId) } ?: return StopResult.NOT_SENT
        if (!target.matches(run)) return StopResult.CHANGED
        run.status.endResult()?.let { return it }
        if (run.cancelRequested) return StopResult.PENDING
        if (run.status !in setOf("starting", "pending", "running", "queued")) return StopResult.NOT_SENT
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        return StopResult.NOT_SENT
    }
    currentCoroutineContext().ensureActive()
    if (!stillCurrent()) return StopResult.CHANGED
    val ack = try {
        interruptRun(target.runId)
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        null
    }
    if (ack != null && target.matches(ack)) {
        ack.status.endResult()?.let { return it }
        if (ack.cancelRequested) return StopResult.PENDING
    }
    return try {
        withTimeoutOrNull(8_000) {
            getRun(target.runId).takeIf { target.matches(it) }?.status?.endResult()
        } ?: StopResult.UNKNOWN
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        StopResult.UNKNOWN
    }
}
