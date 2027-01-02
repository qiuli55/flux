package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.hasText
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.ConversationQueue
import top.qiuli55.flux.mobile.data.RunTarget
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.TaskRunSummary
import top.qiuli55.flux.mobile.data.WaitingMessage

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w320dp-h600dp-mdpi")
class ConversationWorkUiTest {
    @get:Rule val rule = createComposeRule()
    private var current by mutableStateOf(Task(id = "task", description = "核对日志", status = "running", runId = "one"))
    private var queue by mutableStateOf(ConversationQueue(true, listOf(WaitingMessage(4, "soft_priority", "queued", true, "mine"))))
    private val stops = mutableListOf<RunTarget>()
    private val changes = mutableListOf<Long?>()
    private val traces = mutableListOf<String>()
    private val opened = mutableListOf<String>()
    private val sent = mutableListOf<String>()
    private val enqueued = mutableListOf<String>()
    private var key by mutableStateOf("here")
    private var busy by mutableStateOf(false)
    private var refreshes = 0

    private fun render(assistant: Boolean = false, draft: String = "保留草稿") {
        rule.setContent {
            val owner = if (assistant) Task(id = "parent", status = "completed", origin = "assistant") else current
            val children = listOf(V2Message(V2MessageRole.AGENT, "交给执行对话了", "", id = "delegate", delegatedTaskId = current.id))
            val runs = if (assistant) emptyList() else listOf(
                TaskRunSummary("earlier", "task", status = "failed", durationMs = 19_000, commands = 4),
                TaskRunSummary(current.runId!!, "task", status = current.status, durationMs = 6_000, filesRead = 7),
            )
            val work = conversationWork(owner, children, listOf(current), runs, queue, mapOf("mine" to "看一下重试次数"))
            V2ChatScreen(
                chat = V2ChatState(owner.id, "测试对话", "工作电脑", "arch", "m", isAssistant = assistant),
                messages = emptyList(), extraTop = 0.dp, onBack = {}, onDelete = {}, onOpenAgentPicker = {},
                onSend = { sent += it }, onEnqueue = { text, _ -> enqueued += text }, initialDraft = draft, draftScopeKey = key, showHandoff = false,
                currentRunId = owner.runId, taskRunning = owner.status == "running",
                work = work, workBusy = busy, queue = work.queue,
                onRefreshWork = { refreshes++ }, onStopRun = { stops += it },
                onStopTask = { error("must not stop the whole conversation") },
                onChangeQueue = { changes.add(it) }, onOpenRunTrace = { traces += it },
                onOpenConversationSource = { opened += it },
            )
        }
        rule.waitForIdle()
    }

    private fun open() {
        rule.onNodeWithTag("chat_work_open").performClick()
        rule.waitForIdle()
        rule.onNodeWithText("对话任务").assertIsDisplayed()
    }

    @Test fun controlsStayOutOfComposerAndARefreshCannotRetargetStop() {
        render()
        rule.onNodeWithText("撤回").assertDoesNotExist()
        open()
        assertEquals(1, refreshes)
        rule.onNodeWithText("读取 7").assertIsDisplayed()
        rule.onNodeWithText("停止").performClick()
        rule.onNodeWithText("停止这一轮？").assertIsDisplayed()
        rule.runOnIdle { current = current.copy(runId = "two") }
        rule.onNodeWithText("停止运行").assertDoesNotExist()
        assertTrue(stops.isEmpty())
        rule.onNodeWithText("停止").performClick()
        rule.onNodeWithText("停止运行").performClick()
        rule.onNodeWithTag("chat_work_panel").assertDoesNotExist()
        assertEquals(listOf(RunTarget("task", "two")), stops)
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("保留草稿")
        assertTrue(changes.isEmpty() && sent.isEmpty())
    }

    @Test fun withdrawOnlyAfterApprovalKeepsDraftAndSupportsSmallScreenHistory() {
        render()
        open()
        rule.onNodeWithText("看一下重试次数").assertIsDisplayed()
        rule.onNodeWithText("撤回").performClick()
        rule.onNodeWithText("返回").performClick()
        assertTrue(changes.isEmpty())
        rule.onNodeWithText("撤回").performClick()
        rule.onNodeWithText("确认撤回").performClick()
        assertEquals(listOf(4L), changes)
        open()
        rule.onNodeWithTag("chat_work_rows").performScrollToNode(hasText("执行失败"))
        rule.onNodeWithText("执行失败").assertIsDisplayed()
        rule.onNodeWithContentDescription("关闭对话任务").performClick()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("保留草稿")
        assertTrue(sent.isEmpty() && stops.isEmpty())
    }

    @Test fun assistantAllowsTargetedStopWithoutCancellingChatOrOtherTasks() {
        render(assistant = true)
        open()
        rule.onNodeWithText("助理已委派 · 1").assertIsDisplayed()
        rule.onNodeWithText("停止").performClick()
        rule.onNodeWithText("停止运行").performClick()
        assertEquals(listOf(RunTarget("task", "one")), stops)
        open()
        rule.onNodeWithText("去对话").performClick()
        assertEquals(listOf("task"), opened)
        assertTrue(changes.isEmpty() && sent.isEmpty())
    }

    @Test fun changingWorkspaceDiscardsAPendingConfirmationEvenWithIdenticalIds() {
        render()
        open()
        rule.onNodeWithText("停止").performClick()
        rule.runOnIdle { key = "away" }
        rule.onNodeWithTag("chat_work_panel").assertDoesNotExist()
        rule.onNodeWithText("停止运行").assertDoesNotExist()
        assertTrue(stops.isEmpty() && changes.isEmpty())
    }

    @Test fun sendAndStopFollowTheDraftWithoutRetargetingOrChangingQueueMode() {
        render(draft = "")
        rule.onNodeWithTag(V2ComposerTags.INPUT).performTextInput("再核对一遍")
        rule.onNodeWithTag(V2ComposerTags.SEND).performClick()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("")
        assertEquals(listOf("再核对一遍"), enqueued)
        assertTrue(sent.isEmpty() && stops.isEmpty())
        rule.onNodeWithTag(V2ComposerTags.SEND).performClick()
        rule.onNodeWithText("停止运行").assertIsDisplayed()
        rule.runOnIdle { current = current.copy(runId = "new") }
        rule.onNodeWithText("停止运行").assertDoesNotExist()
        assertTrue(stops.isEmpty())
    }

    @Test fun chattingWithAssistantWhileAChildIsRunningNeverQueuesAgainstThatChild() {
        render(assistant = true, draft = "进度如何")
        rule.onNodeWithTag(V2ComposerTags.SEND).performClick()
        assertEquals(listOf("进度如何"), sent)
        assertTrue(stops.isEmpty() && enqueued.isEmpty())
        rule.onNodeWithTag(V2ComposerTags.SEND).assertIsNotEnabled()
        open()
        rule.onNodeWithText("助理已委派 · 1").assertIsDisplayed()
        rule.onNodeWithText("停止").performClick()
        rule.onNodeWithText("返回").performClick()
        assertTrue(stops.isEmpty())
    }

    @Test fun resumeAppliesOnlyToThePausedMessagesThatWereReviewed() {
        current = current.copy(status = "cancelled")
        queue = queue.copy(items = listOf(queue.items.single().copy(state = "paused")))
        render()
        open()
        rule.onNodeWithText("恢复队列").performClick()
        rule.runOnIdle {
            queue = queue.copy(items = queue.items + WaitingMessage(5, "queue", "paused", true, "new"))
        }
        rule.onNodeWithText("返回").assertDoesNotExist()
        assertTrue(changes.isEmpty())
        rule.onNodeWithText("恢复队列").performClick()
        rule.onNodeWithText("确认恢复").performClick()
        assertEquals(listOf<Long?>(null), changes)
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("保留草稿")
    }

    @Test fun remoteClaimCannotBecomeLocalWithdrawalAndBusyStateLocksWrites() {
        render()
        open()
        rule.onNodeWithText("撤回").performClick()
        rule.runOnIdle { queue = queue.copy(items = listOf(queue.items.single().copy(state = "claimed", withdrawable = false))) }
        rule.onNodeWithText("确认撤回").assertDoesNotExist()
        rule.onNodeWithText("撤回").assertDoesNotExist()
        rule.runOnIdle { busy = true }
        rule.onNodeWithText("停止").assertIsNotEnabled()
        assertTrue(stops.isEmpty() && changes.isEmpty())
    }
}
