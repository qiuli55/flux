package top.qiuli55.flux.mobile.notify

import top.qiuli55.flux.mobile.data.NotificationPrefs
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.ui.v2.V2TaskStatus
import top.qiuli55.flux.mobile.ui.v2.isFinished
import top.qiuli55.flux.mobile.ui.v2.toV2TaskStatus
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** 两类系统提醒：决策到达、任务结束。 */
enum class AlertKind { DECISION, FINISHED }

enum class TaskAlertServiceAction { START, STOP, KEEP }

/**
 * 决定关注服务是否启停。启动判断必须独立分页拉取全部未结束任务，不能依赖首页
 * 默认只返回的前 50 条：进行中的旧任务被更新的已完成任务挤出首页后仍要关注。
 */
fun taskAlertServiceAction(
    bootReady: Boolean,
    prefsReady: Boolean,
    prefs: NotificationPrefs,
    notificationReady: Boolean,
    unfinishedCount: Int?,
): TaskAlertServiceAction {
    // DataStore 尚未读回时不能按默认开关误启或误停。
    if (!prefsReady) return TaskAlertServiceAction.KEEP
    if (!bootReady || !prefs.anyAlertEnabled || !notificationReady) {
        return TaskAlertServiceAction.STOP
    }
    // 独立拉取失败也先启动，由服务每 5 秒重试，避免网络抖动漏掉提醒。
    if (unfinishedCount == null) return TaskAlertServiceAction.START
    if (unfinishedCount > 0) return TaskAlertServiceAction.START
    // 0 不能直接 STOP：服务可能正在回查刚结束的任务、尚未发完成提醒；
    // 让它自行轮询确认没有未结束任务后退出。
    return TaskAlertServiceAction.KEEP
}

/** 一条系统通知的标题与正文（全部 zh-CN）。 */
data class NotificationContent(val title: String, val body: String)

// ------------------------------------------------------------------ 去重

/**
 * 同一决策 id / 同一轮 run 的完成只发一次。
 *
 * 服务可能在进程重建后重新开始轮询，所以键集合可以带初始值（服务从
 * SharedPreferences 恢复），避免重启后把同一条提醒又弹一遍。
 */
class AlertDeduplicator(
    private val limit: Int = 200,
    initial: Collection<String> = emptyList(),
) {
    private val seen = LinkedHashSet<String>().apply { addAll(initial) }

    /** 第一次见到返回 true；重复键返回 false。 */
    fun firstTime(key: String): Boolean {
        if (!seen.add(key)) return false
        while (seen.size > limit) seen.remove(seen.first())
        return true
    }

    /** 发送失败时撤销，等权限恢复后还能再试。 */
    fun forget(key: String) {
        seen.remove(key)
    }

    fun contains(key: String): Boolean = key in seen

    fun snapshot(): List<String> = seen.toList()
}

// ------------------------------------------------------------------ 该不该发

/**
 * 开关关掉就不发；用户此刻正在前台看这条对话时也不弹，
 * 在后台 / 别的页面 / 别的对话仍然照发。
 */
fun shouldSendAlert(
    kind: AlertKind,
    prefs: NotificationPrefs,
    taskId: String,
    appForeground: Boolean,
    viewedTaskId: String?,
): Boolean {
    val enabled = when (kind) {
        AlertKind.DECISION -> prefs.decisionAlerts
        AlertKind.FINISHED -> prefs.taskAlerts
    }
    if (!enabled) return false
    return !(appForeground && viewedTaskId == taskId)
}

// ------------------------------------------------------------------ 取消已发通知

/**
 * 关闭开关时应撤销已发出的同类通知；但偏好还没从 DataStore 读回时不能动。
 *
 * 冷启动的初始值里 taskAlerts 默认 false：若在 notifPrefsReady 之前就按
 * 「开关为 false」取消，会把用户还没点的完成通知直接清掉。
 */
fun shouldCancelPostedAlerts(
    kind: AlertKind,
    prefs: NotificationPrefs,
    prefsReady: Boolean,
): Boolean {
    if (!prefsReady) return false
    val enabled = when (kind) {
        AlertKind.DECISION -> prefs.decisionAlerts
        AlertKind.FINISHED -> prefs.taskAlerts
    }
    return !enabled
}

// ------------------------------------------------------------------ 轮询状态迁移

/**
 * 上一轮还在关注、这一轮却已不在「未结束」列表里的任务：需要回查详情确认终态。
 *
 * 关注服务现在只轮询未结束任务（避免旧任务被 50 条截断），已完成的任务会直接
 * 从列表消失；只有靠这份差集回查，才能发出「完成 / 失败 / 取消」提醒。
 * 上一轮已经是终态的不再回查；进程刚启动、没有上一轮状态时也为空。
 */
fun goneWatchedTaskIds(
    activeIds: Set<String>,
    lastStatuses: Map<String, V2TaskStatus>,
): List<String> = lastStatuses
    .filter { (id, status) -> id !in activeIds && !status.isFinished }
    .keys
    .toList()

/**
 * 只保留未结束任务的状态：id → 状态。
 *
 * 服务用 listUnfinishedTasks() 轮询，本意是「后端只回未结束任务」；但旧后端会忽略
 * unfinished 参数，把已结束任务（done / failed / canceled）也一起返回。若照单记录
 * lastStatuses，刚结束的任务会先被本轮终态覆盖、又仍留在 activeIds 里，
 * goneWatchedTaskIds 永远为空，永远不回查、永远不发完成通知。所以这里过滤掉已结束
 * 任务：已结束任务既不写/覆盖 lastStatuses，也不进入 activeIds，下一轮才能作为
 * 「上一轮关注、这一轮消失」的差集被回查补发。首次见到即已结束的历史任务因此
 * 不会进 lastStatuses，也就不会被补弹。
 */
fun unfinishedTaskStatuses(tasks: List<Task>): Map<String, V2TaskStatus> =
    tasks
        .filter { !it.status.toV2TaskStatus().isFinished }
        .associate { it.id to it.status.toV2TaskStatus() }

/**
 * 原地迁移回查到详情的已跟踪任务，返回迁移后是否仍需跟踪。
 *
 * 旧后端会忽略 unfinished / offset 分页参数，分页器只能反复取得相同的前 200 条。
 * 仍运行的已跟踪任务被这 200 条已结束任务挤出列表后，回查若仍是未结束状态，必须
 * 保留跟踪并更新为最新状态（例如 running → waiting），不能当成已消失而删除。
 * 不把它塞回本列表的 activeIds：下一轮仍要通过差集回查，直到发现终态后移除并发提醒。
 */
fun applyLookedUpTaskStatus(
    lastStatuses: MutableMap<String, V2TaskStatus>,
    task: Task,
): Boolean {
    val status = task.status.toV2TaskStatus()
    return if (status.isFinished) {
        lastStatuses.remove(task.id)
        false
    } else {
        lastStatuses[task.id] = status
        true
    }
}

// ------------------------------------------------------------------ 去重键

/**
 * 决策去重键：优先用后端决策 id；旧后端只给 waiting 状态时退回 run / 状态。
 * 不在等待决策时返回 null。
 */
fun decisionKey(task: Task): String? {
    val decision = task.pendingDecision
    if (decision != null) {
        val identity = decision.id?.takeIf { it.isNotBlank() }
            ?: decision.question?.takeIf { it.isNotBlank() }?.take(80)
            ?: "pending"
        return "decision:${task.id}:$identity"
    }
    if (task.status == "waiting_for_user_decision") {
        return "decision:${task.id}:${task.runId ?: "waiting"}"
    }
    return null
}

/** 完成去重键：同一轮 run 只提醒一次；没有 runId 时退回任务 id + 终态。 */
fun finishedKey(task: Task): String? {
    if (!task.status.toV2TaskStatus().isFinished) return null
    return "finished:${task.id}:${task.runId ?: task.status}"
}

// ------------------------------------------------------------------ 文案

/** 对话标题：描述的首个非空行，过长截断。 */
internal fun taskTitle(task: Task): String =
    task.description.lineSequence()
        .map { it.trim() }
        .firstOrNull { it.isNotEmpty() }
        ?.take(40)
        ?: "未命名任务"

private fun taskSummary(task: Task): String? {
    val element = task.result ?: return null
    return runCatching {
        when (element) {
            is JsonPrimitive -> element.content
            is JsonObject -> (element["summary"] ?: element["message"] ?: element["text"])
                ?.let { it as? JsonPrimitive }
                ?.content
            else -> null
        }
    }.getOrNull()?.takeIf { it.isNotBlank() }?.take(120)
}

/** 决策通知：标题带对话名，正文用 question / context，不要只写「有新决策」。 */
fun decisionContent(task: Task): NotificationContent {
    val decision = task.pendingDecision
    val body = decision?.question?.takeIf { it.isNotBlank() }
        ?: decision?.context?.takeIf { it.isNotBlank() }
        ?: decision?.recommendation?.takeIf { it.isNotBlank() }
        ?: "任务在等你确认后才能继续"
    return NotificationContent(
        title = "等你决策：${taskTitle(task)}",
        body = body.take(140),
    )
}

/** 完成通知：区分已完成 / 执行失败 / 已取消，并带上对话标题。 */
fun finishedContent(task: Task): NotificationContent {
    val title = taskTitle(task)
    return when (task.status.toV2TaskStatus()) {
        V2TaskStatus.DONE -> NotificationContent(
            title = "任务已完成：$title",
            body = taskSummary(task) ?: "点击查看结果",
        )
        V2TaskStatus.FAILED -> NotificationContent(
            title = "任务执行失败：$title",
            body = taskSummary(task) ?: "点击查看失败原因",
        )
        V2TaskStatus.CANCELED -> NotificationContent(
            title = "任务已取消：$title",
            body = taskSummary(task) ?: "点击查看任务详情",
        )
        else -> NotificationContent(
            title = "任务已结束：$title",
            body = taskSummary(task) ?: "点击查看任务详情",
        )
    }
}
