package top.qiuli55.flux.mobile.notify

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.Decision
import top.qiuli55.flux.mobile.data.NotificationPrefs
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.ui.v2.V2TaskStatus

/**
 * 提醒规则全部是纯函数：开关、前台抑制、去重键、文案、权限状态。
 * 不依赖 Android 框架，跑得也快。
 */
class NotificationPolicyTest {

    private fun task(
        id: String = "t-1",
        status: String = "running",
        decision: Decision? = null,
        runId: String? = "run-1",
        description: String = "生产库迁移方案确认",
    ) = Task(
        id = id,
        description = description,
        status = status,
        pendingDecision = decision,
        runId = runId,
    )

    // ---------------------------------------------------------- 默认值

    @Test
    fun `notification prefs keep the old defaults`() {
        val prefs = NotificationPrefs()
        assertTrue(prefs.decisionAlerts)
        assertFalse(prefs.taskAlerts)
        assertTrue(prefs.haptics)
        assertFalse(prefs.reduceMotion)
        assertTrue(prefs.anyAlertEnabled)
    }

    // ---------------------------------------------------------- 冷启动取消

    @Test
    fun `cold start defaults never cancel posted alerts before prefs are ready`() {
        // 冷启动初始值：decisionAlerts=true、taskAlerts=false，但 DataStore 还没读回。
        val coldStart = NotificationPrefs()
        assertFalse(shouldCancelPostedAlerts(AlertKind.DECISION, coldStart, prefsReady = false))
        assertFalse(shouldCancelPostedAlerts(AlertKind.FINISHED, coldStart, prefsReady = false))
    }

    @Test
    fun `only a ready and disabled switch cancels its posted alerts`() {
        val allOff = NotificationPrefs(decisionAlerts = false, taskAlerts = false)
        assertTrue(shouldCancelPostedAlerts(AlertKind.DECISION, allOff, prefsReady = true))
        assertTrue(shouldCancelPostedAlerts(AlertKind.FINISHED, allOff, prefsReady = true))

        val allOn = NotificationPrefs(decisionAlerts = true, taskAlerts = true)
        assertFalse(shouldCancelPostedAlerts(AlertKind.DECISION, allOn, prefsReady = true))
        assertFalse(shouldCancelPostedAlerts(AlertKind.FINISHED, allOn, prefsReady = true))
    }

    // ---------------------------------------------------------- 服务启停

    private fun serviceAction(
        bootReady: Boolean = true,
        prefsReady: Boolean = true,
        prefs: NotificationPrefs = NotificationPrefs(decisionAlerts = true, taskAlerts = true),
        notificationReady: Boolean = true,
        unfinishedCount: Int? = 1,
    ) = taskAlertServiceAction(
        bootReady, prefsReady, prefs, notificationReady, unfinishedCount,
    )

    @Test
    fun `service keeps its state until preferences are ready`() {
        val defaults = NotificationPrefs()
        assertEquals(TaskAlertServiceAction.KEEP, serviceAction(prefsReady = false, prefs = defaults))
        assertEquals(TaskAlertServiceAction.KEEP, serviceAction(prefsReady = false, unfinishedCount = 0))
        assertEquals(TaskAlertServiceAction.KEEP, serviceAction(prefsReady = false, unfinishedCount = null))
    }

    @Test
    fun `service stops for unavailable prerequisites`() {
        assertEquals(TaskAlertServiceAction.STOP, serviceAction(bootReady = false))
        assertEquals(TaskAlertServiceAction.STOP, serviceAction(notificationReady = false))
        assertEquals(
            TaskAlertServiceAction.STOP,
            serviceAction(prefs = NotificationPrefs(decisionAlerts = false, taskAlerts = false)),
        )
    }

    @Test
    fun `service starts when an old unfinished task is beyond the first home page`() {
        // 独立分页拉到的进行中的旧任务即使被 50 条更新的已完成任务挤出首页，也要启动。
        assertEquals(TaskAlertServiceAction.START, serviceAction(unfinishedCount = 1))
    }

    @Test
    fun `service keeps running to confirm completion when no tasks are unfinished`() {
        assertEquals(TaskAlertServiceAction.KEEP, serviceAction(unfinishedCount = 0))
    }

    @Test
    fun `service starts and retries when independent task lookup fails`() {
        assertEquals(TaskAlertServiceAction.START, serviceAction(unfinishedCount = null))
    }

    // ---------------------------------------------------------- 轮询差集

    @Test
    fun `tasks gone from the unfinished list are looked up unless already finished`() {
        val last = mapOf(
            "running" to V2TaskStatus.RUNNING,
            "waiting" to V2TaskStatus.WAITING,
            "done" to V2TaskStatus.DONE,
        )
        // waiting 这轮还在未结束列表里；running 不见了需要回查终态；done 已结束不再回查。
        assertEquals(listOf("running"), goneWatchedTaskIds(setOf("waiting"), last))
        // 服务刚启动没有上一轮状态：不会把历史任务补弹一遍。
        assertTrue(goneWatchedTaskIds(setOf("running", "waiting"), emptyMap()).isEmpty())
    }

    // ---------------------------------------------------------- 旧后端忽略 unfinished

    @Test
    fun `unfinished statuses drop every terminal task`() {
        // 直接测纯函数：混合状态只保留未结束的，已结束的一律剔除。
        val statuses = unfinishedTaskStatuses(
            listOf(
                task(id = "r", status = "running"),
                task(id = "w", status = "waiting_for_user_decision"),
                task(id = "q", status = "queued"),
                task(id = "d", status = "done"),
                task(id = "f", status = "failed"),
                task(id = "c", status = "canceled"),
            ),
        )
        assertEquals(
            mapOf(
                "r" to V2TaskStatus.RUNNING,
                "w" to V2TaskStatus.WAITING,
                "q" to V2TaskStatus.QUEUED,
            ),
            statuses,
        )
    }

    @Test
    fun `old backend replaying a finished task still surfaces the completion diff`() {
        // 复刻 evaluate 的取值顺序：先算未结束状态，再 putAll，最后按未结束 id 求差集。
        val lastStatuses = mutableMapOf<String, V2TaskStatus>()

        // 第一轮：t-1 运行中，另有一条历史 done（旧后端忽略 unfinished 一并返回）。
        val firstUnfinished = unfinishedTaskStatuses(
            listOf(
                task(id = "t-1", status = "running"),
                task(id = "old", status = "done"),
            ),
        )
        // 记录到的状态只含未结束任务。
        assertEquals(mapOf("t-1" to V2TaskStatus.RUNNING), firstUnfinished)
        lastStatuses.putAll(firstUnfinished)
        // t-1 还在未结束列表里：本轮差集为空。
        assertTrue(goneWatchedTaskIds(firstUnfinished.keys, lastStatuses).isEmpty())

        // 第二轮：旧后端仍返回 t-1，但状态已是 done；历史 done 仍在。
        val secondUnfinished = unfinishedTaskStatuses(
            listOf(
                task(id = "t-1", status = "done"),
                task(id = "old", status = "done"),
            ),
        )
        lastStatuses.putAll(secondUnfinished)
        // lastStatuses 未被本轮终态覆盖：仍是上一轮的 RUNNING。
        assertEquals(V2TaskStatus.RUNNING, lastStatuses["t-1"])
        // activeIds 不含 t-1：已结束任务不进未结束集合。
        assertFalse("t-1" in secondUnfinished.keys)
        // t-1 成为「上一轮关注、这一轮消失」的差集，触发回查。
        assertEquals(listOf("t-1"), goneWatchedTaskIds(secondUnfinished.keys, lastStatuses))

        // 回查到的 done 任务：完成去重键非空，开关开 + 后台时会走完成通知路径。
        val found = task(id = "t-1", status = "done")
        assertTrue(finishedKey(found) != null)
        val prefs = NotificationPrefs(taskAlerts = true)
        assertTrue(shouldSendAlert(AlertKind.FINISHED, prefs, found.id, appForeground = false, viewedTaskId = null))
    }

    @Test
    fun `first-seen finished history never enters the tracked state`() {
        val lastStatuses = mutableMapOf<String, V2TaskStatus>()
        // 首轮就带回一堆历史已结束任务：都不该进 lastStatuses，也就不该补弹。
        val unfinished = unfinishedTaskStatuses(
            listOf(
                task(id = "a", status = "done"),
                task(id = "b", status = "failed"),
                task(id = "c", status = "canceled"),
            ),
        )
        lastStatuses.putAll(unfinished)
        assertTrue(lastStatuses.isEmpty())
        assertTrue(goneWatchedTaskIds(unfinished.keys, lastStatuses).isEmpty())
    }

    @Test
    fun `old backend first page keeps a displaced running task tracked until lookup finishes`() {
        val lastStatuses = mutableMapOf<String, V2TaskStatus>()
        val watched = task(id = "watched", status = "running")

        // 第 1 轮：跟踪任务还在列表内，记录 running，本轮无需回查。
        val firstPage = List(200) { index -> task(id = "old-$index", status = "done") }
        val firstUnfinished = unfinishedTaskStatuses(listOf(watched) + firstPage.take(199))
        lastStatuses.putAll(firstUnfinished)
        assertEquals(mapOf("watched" to V2TaskStatus.RUNNING), lastStatuses)
        assertTrue(goneWatchedTaskIds(firstUnfinished.keys, lastStatuses).isEmpty())

        // 第 2 轮：旧后端忽略 unfinished / offset，只返回前 200 条已结束任务。
        // 被挤出的任务进入差集，但回查仍是 running；原地迁移必须保留跟踪状态。
        val secondUnfinished = unfinishedTaskStatuses(firstPage)
        lastStatuses.putAll(secondUnfinished)
        val secondGone = goneWatchedTaskIds(secondUnfinished.keys, lastStatuses)
        assertEquals(listOf("watched"), secondGone)
        assertTrue(secondUnfinished.isEmpty())
        assertTrue(applyLookedUpTaskStatus(lastStatuses, watched))
        assertEquals(mapOf("watched" to V2TaskStatus.RUNNING), lastStatuses)
        // 列表里没有未结束任务，但保留的跟踪状态表明服务仍不能退出。
        assertFalse(secondUnfinished.isEmpty() && lastStatuses.isEmpty())

        // 第 3 轮：仍在列表外，差集再次触发回查；这次 done 才移除跟踪并发完成提醒。
        val thirdUnfinished = unfinishedTaskStatuses(firstPage)
        lastStatuses.putAll(thirdUnfinished)
        assertEquals(listOf("watched"), goneWatchedTaskIds(thirdUnfinished.keys, lastStatuses))
        val finished = task(id = "watched", status = "done")
        assertFalse(applyLookedUpTaskStatus(lastStatuses, finished))
        assertTrue(finishedKey(finished) != null)
        val prefs = NotificationPrefs(taskAlerts = true)
        assertTrue(
            shouldSendAlert(
                AlertKind.FINISHED,
                prefs,
                finished.id,
                appForeground = false,
                viewedTaskId = null,
            ),
        )
        assertTrue(lastStatuses.isEmpty())

        // 再下一轮：状态已移除，差集为空，不会再次回查或重复通知。
        assertTrue(goneWatchedTaskIds(thirdUnfinished.keys, lastStatuses).isEmpty())
    }

    @Test
    fun `unfinished lookup refreshes the retained task status`() {
        val last = mutableMapOf(
            "watched" to V2TaskStatus.RUNNING,
            "other" to V2TaskStatus.QUEUED,
        )
        assertTrue(
            applyLookedUpTaskStatus(
                last,
                task(id = "watched", status = "waiting_for_user_decision"),
            ),
        )
        assertEquals(
            mapOf("watched" to V2TaskStatus.WAITING, "other" to V2TaskStatus.QUEUED),
            last,
        )
        // 终态必须实际删除对应条目，并保留其他仍在跟踪的任务。
        assertFalse(
            applyLookedUpTaskStatus(
                last,
                task(id = "watched", status = "done"),
            ),
        )
        assertEquals(mapOf("other" to V2TaskStatus.QUEUED), last)
    }

    @Test
    fun `displaced watched task lookup deduplicates its decision alert`() {
        val lastStatuses = mutableMapOf<String, V2TaskStatus>()
        val watched = task(id = "watched", status = "running")
        val firstUnfinished = unfinishedTaskStatuses(listOf(watched))
        lastStatuses.putAll(firstUnfinished)
        assertTrue(goneWatchedTaskIds(firstUnfinished.keys, lastStatuses).isEmpty())

        // 旧后端忽略 unfinished / offset，下一轮只回前 200 条已结束任务。
        val oldCompleted = List(200) { index -> task(id = "old-$index", status = "done") }
        val secondUnfinished = unfinishedTaskStatuses(oldCompleted)
        lastStatuses.putAll(secondUnfinished)
        assertEquals(listOf("watched"), goneWatchedTaskIds(secondUnfinished.keys, lastStatuses))

        val waiting = task(
            id = "watched",
            status = "waiting_for_user_decision",
            decision = Decision(id = "decision-1", question = "是否继续？"),
        )
        assertTrue(applyLookedUpTaskStatus(lastStatuses, waiting))
        assertEquals(V2TaskStatus.WAITING, lastStatuses["watched"])
        val key = requireNotNull(decisionKey(waiting))

        val prefs = NotificationPrefs(decisionAlerts = true)
        val allowed = shouldSendAlert(
            AlertKind.DECISION,
            prefs,
            waiting.id,
            appForeground = false,
            viewedTaskId = null,
        )
        assertTrue(allowed)
        val dedupe = AlertDeduplicator()
        assertTrue(dedupe.firstTime(key))

        // 下一轮仍回查同一决策：差集继续回查，但去重键不能再次通过。
        assertEquals(listOf("watched"), goneWatchedTaskIds(secondUnfinished.keys, lastStatuses))
        assertFalse(dedupe.firstTime(key))
    }

    @Test
    fun `suppressed looked up decision does not consume its dedupe key`() {
        val waiting = task(
            id = "watched",
            status = "waiting_for_user_decision",
            decision = Decision(id = "decision-1", question = "是否继续？"),
        )
        val key = requireNotNull(decisionKey(waiting))
        val prefs = NotificationPrefs(decisionAlerts = true)
        assertFalse(
            shouldSendAlert(
                AlertKind.DECISION,
                prefs,
                waiting.id,
                appForeground = true,
                viewedTaskId = waiting.id,
            ),
        )

        // 与服务一致，shouldSendAlert 为 false 时短路，不调用 firstTime 消耗去重键。
        val dedupe = AlertDeduplicator()
        assertFalse(dedupe.contains(key))
        assertTrue(dedupe.firstTime(key))
        assertFalse(
            shouldSendAlert(
                AlertKind.DECISION,
                NotificationPrefs(decisionAlerts = false),
                waiting.id,
                appForeground = false,
                viewedTaskId = null,
            ),
        )
    }

    // ---------------------------------------------------------- 开关

    @Test
    fun `decision alert only fires when the switch is on`() {
        val on = NotificationPrefs(decisionAlerts = true)
        val off = NotificationPrefs(decisionAlerts = false)
        assertTrue(shouldSendAlert(AlertKind.DECISION, on, "t-1", appForeground = false, viewedTaskId = null))
        assertFalse(shouldSendAlert(AlertKind.DECISION, off, "t-1", appForeground = false, viewedTaskId = null))
    }

    @Test
    fun `finished alert only fires when the switch is on`() {
        val on = NotificationPrefs(taskAlerts = true)
        val off = NotificationPrefs(taskAlerts = false)
        assertTrue(shouldSendAlert(AlertKind.FINISHED, on, "t-1", appForeground = false, viewedTaskId = null))
        assertFalse(shouldSendAlert(AlertKind.FINISHED, off, "t-1", appForeground = false, viewedTaskId = null))
    }

    // ---------------------------------------------------------- 前台抑制

    @Test
    fun `viewing the same task in foreground suppresses the alert`() {
        val prefs = NotificationPrefs(decisionAlerts = true, taskAlerts = true)
        assertFalse(shouldSendAlert(AlertKind.DECISION, prefs, "t-1", true, "t-1"))
        assertFalse(shouldSendAlert(AlertKind.FINISHED, prefs, "t-1", true, "t-1"))
    }

    @Test
    fun `background or another page still alerts`() {
        val prefs = NotificationPrefs(decisionAlerts = true, taskAlerts = true)
        // 后台，即使上次停在同一条对话
        assertTrue(shouldSendAlert(AlertKind.DECISION, prefs, "t-1", false, "t-1"))
        // 前台，但在别的页面 / 别的对话
        assertTrue(shouldSendAlert(AlertKind.DECISION, prefs, "t-1", true, null))
        assertTrue(shouldSendAlert(AlertKind.DECISION, prefs, "t-1", true, "t-2"))
    }

    // ---------------------------------------------------------- 去重键

    @Test
    fun `decision key is stable for the same decision id`() {
        val decision = Decision(id = "d-9", question = "是否继续？")
        val first = decisionKey(task(status = "waiting_for_user_decision", decision = decision))
        val second = decisionKey(task(status = "waiting_for_user_decision", decision = decision))
        assertEquals(first, second)
        assertEquals("decision:t-1:d-9", first)
    }

    @Test
    fun `decision key falls back to waiting status and run id`() {
        val key = decisionKey(task(status = "waiting_for_user_decision", decision = null, runId = "run-7"))
        assertEquals("decision:t-1:run-7", key)
        assertNull(decisionKey(task(status = "running")))
    }

    @Test
    fun `finished key only exists for terminal states`() {
        assertNull(finishedKey(task(status = "running")))
        assertEquals("finished:t-1:run-1", finishedKey(task(status = "done")))
        assertEquals("finished:t-1:run-1", finishedKey(task(status = "failed")))
        assertEquals("finished:t-1:run-1", finishedKey(task(status = "canceled")))
    }

    @Test
    fun `dedupe keeps each key once and forgets on failure`() {
        val dedupe = AlertDeduplicator(limit = 3)
        assertTrue(dedupe.firstTime("a"))
        assertFalse(dedupe.firstTime("a"))
        assertTrue(dedupe.firstTime("b"))
        dedupe.forget("a")
        assertTrue(dedupe.firstTime("a"))
        // 超出上限时丢掉最早的键，但不会误伤刚加入的
        dedupe.firstTime("c")
        dedupe.firstTime("d")
        assertTrue(dedupe.contains("d"))
        assertTrue(dedupe.snapshot().size <= 3)
    }

    // ---------------------------------------------------------- 文案

    @Test
    fun `decision notification shows the conversation and the question`() {
        val content = decisionContent(
            task(
                status = "waiting_for_user_decision",
                decision = Decision(id = "d-1", question = "是否执行生产库迁移？"),
            ),
        )
        assertTrue(content.title.contains("生产库迁移方案确认"))
        assertEquals("是否执行生产库迁移？", content.body)
    }

    @Test
    fun `decision notification falls back to a clear generic body`() {
        val content = decisionContent(task(status = "waiting_for_user_decision", decision = null))
        assertTrue(content.title.contains("等你决策"))
        assertTrue(content.body.isNotBlank())
        assertFalse(content.body == "有新决策")
    }

    @Test
    fun `finished notification distinguishes done failed and canceled`() {
        val done = finishedContent(task(status = "done"))
        assertTrue(done.title.contains("已完成"))
        assertTrue(done.title.contains("生产库迁移方案确认"))

        val failed = finishedContent(task(status = "failed"))
        assertTrue(failed.title.contains("执行失败"))

        val canceled = finishedContent(task(status = "canceled"))
        assertTrue(canceled.title.contains("已取消"))
    }

    // ---------------------------------------------------------- 权限状态

    @Test
    fun `missing permission explains how to open system settings`() {
        val problem = notificationProblem(
            NotificationStatus(permissionGranted = false),
            decisionAlerts = true,
            taskAlerts = false,
        )
        assertTrue(problem != null && problem.contains("系统设置"))
        assertFalse(NotificationStatus(permissionGranted = false).canDeliver(AlertKind.DECISION))
    }

    @Test
    fun `app level switch off is reported`() {
        val problem = notificationProblem(
            NotificationStatus(appNotificationsEnabled = false),
            decisionAlerts = true,
            taskAlerts = false,
        )
        assertTrue(problem != null && problem.contains("系统设置"))
    }

    @Test
    fun `only the enabled alert channel is checked`() {
        val disabledDecision = NotificationStatus(decisionChannelEnabled = false)
        // 决策提醒关着时，不因为它渠道被关就报警
        assertNull(notificationProblem(disabledDecision, decisionAlerts = false, taskAlerts = false))
        assertTrue(notificationProblem(disabledDecision, decisionAlerts = true, taskAlerts = false) != null)

        val disabledFinished = NotificationStatus(finishedChannelEnabled = false)
        assertNull(notificationProblem(disabledFinished, decisionAlerts = true, taskAlerts = false))
        assertTrue(notificationProblem(disabledFinished, decisionAlerts = false, taskAlerts = true) != null)
    }

    @Test
    fun `healthy status has no problem and can deliver both kinds`() {
        val status = NotificationStatus()
        assertNull(notificationProblem(status, decisionAlerts = true, taskAlerts = true))
        assertTrue(status.canDeliver(AlertKind.DECISION))
        assertTrue(status.canDeliver(AlertKind.FINISHED))
    }
}
