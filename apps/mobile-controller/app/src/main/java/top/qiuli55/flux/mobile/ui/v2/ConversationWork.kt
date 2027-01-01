package top.qiuli55.flux.mobile.ui.v2

import top.qiuli55.flux.mobile.data.ConversationQueue
import top.qiuli55.flux.mobile.data.RunTarget
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.TaskRunSummary
import top.qiuli55.flux.mobile.data.WaitingMessage
import top.qiuli55.flux.mobile.data.canChange
import top.qiuli55.flux.mobile.data.isWorkKey

/** A projection of one conversation. References to other chats are not assignments. */
internal data class ConversationWork(
    val task: Task,
    val current: TaskRunSummary?,
    val history: List<TaskRunSummary>,
    val children: List<DelegatedWork>,
    val queue: ConversationQueue,
    val previews: Map<String, String>,
) {
    val target = RunTarget.running(task)?.takeIf { current == null || current.status in activeStates }
    val visibleQueue = queue.items.filterNot { it.mode == "team_report" || it.mode == "wake" }.distinctBy { it.seq }
    val resumable = queue.canChange(null, task)
    val liveCount = visibleQueue.size + children.count { it.task?.status in openStates } +
        if (task.origin != "assistant" && task.status in openStates) 1 else 0

    val showButton = liveCount > 0 || resumable || children.isNotEmpty() ||
        history.isNotEmpty() || current != null

    fun queueLabel(row: WaitingMessage): String =
        if (row.mode == "assignment") "助理分派的任务"
        else previews[row.clientMessageId]?.takeIf { it.isNotBlank() } ?: "消息 #${row.seq}"

    fun includes(target: RunTarget): Boolean =
        this.target == target || children.any { RunTarget.running(it.task) == target }
}

private val activeStates = setOf("running", "queued", "starting", "pending")
private val openStates = activeStates + setOf("waiting_for_user_decision", "cancelling")

internal data class DelegatedWork(val id: String, val label: String, val task: Task?)

internal fun conversationWork(
    task: Task,
    messages: List<V2Message>,
    tasks: List<Task>,
    runs: List<TaskRunSummary>,
    queue: ConversationQueue,
    previews: Map<String, String>,
): ConversationWork {
    val linked = if (task.origin == "assistant") {
        val known = tasks.filter { it.origin == "chat" }.associateBy { it.id }
        messages.asReversed().asSequence()
            .filter { it.role == V2MessageRole.AGENT && it.kind == "text" && it.id.isNotBlank() }
            .mapNotNull { message ->
                val id = message.delegatedTaskId?.takeIf { it.isWorkKey() && it != task.id }
                    ?: return@mapNotNull null
                val child = known[id]
                val label = child?.description?.takeIf(String::isNotBlank) ?: message.delegatedDescription
                DelegatedWork(id, label?.trim()?.takeIf(String::isNotEmpty)?.take(96) ?: "已委派任务", child)
            }
            .distinctBy { it.id }
            .sortedBy { if (it.task?.status in openStates) 0 else 1 }
            .toList()
    } else emptyList()
    val own = runs.filter { it.taskId == task.id && it.runId.isWorkKey() }.distinctBy { it.runId }
    val current = own.firstOrNull { it.runId == task.runId }
    // The task may already point to a new run by the time the run list arrives.
    // Show only terminal runs in history. Never treat another active run as a control.
    val history = own.asReversed().filter {
        it.status in setOf("completed", "cancelled", "canceled", "interrupted", "failed", "timeout") &&
            (task.status !in openStates || it.runId != task.runId)
    }.take(5)
    return ConversationWork(
        task, current, history, linked,
        queue.takeIf {
            it.supported && task.origin == "chat" &&
                task.modelSource in setOf(null, "native", "byok") && task.offerId.isNullOrBlank()
        }
            ?: ConversationQueue(),
        previews,
    )
}

/** A displayed confirmation is immutable. Validate it again after any intervening refresh. */
internal sealed interface ReviewedWork {
    data class Stop(val target: RunTarget, val label: String) : ReviewedWork
    data class Withdraw(val item: WaitingMessage, val label: String) : ReviewedWork
    data class Resume(val queued: ConversationQueue, val previousRun: String?) : ReviewedWork

    fun current(work: ConversationWork): Boolean = when (this) {
        is Stop -> work.includes(target)
        is Withdraw -> work.queue.canChange(item.seq, work.task) &&
            work.queue.items.singleOrNull { it.seq == item.seq } == item
        is Resume -> work.resumable && work.queue == queued && work.task.runId == previousRun
    }
}

internal fun workStatus(state: String) = when (state) {
    "running" -> "进行中"
    "starting", "pending" -> "准备中"
    "waiting_for_user_decision" -> "待确认"
    "queued" -> "排队中"
    "completed" -> "已完成"
    "cancelled", "canceled" -> "已停止"
    "cancelling" -> "正在停止"
    "failed" -> "执行失败"
    "timeout" -> "已超时"
    "interrupted" -> "已中断"
    else -> "待核对"
}

internal fun WaitingMessage.waitLabel(): String = when (state) {
    "paused", "held" -> "已暂停"
    "preparing" -> "后台准备中"
    "ready" -> "准备就绪"
    "queued" -> if (mode == "soft_priority") "等待插入" else "排队中"
    "claimed", "dispatching" -> "正在交接"
    else -> "待核对"
}
