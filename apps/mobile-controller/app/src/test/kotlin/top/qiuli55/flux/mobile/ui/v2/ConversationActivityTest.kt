package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.ViewModelStoreOwner
import androidx.lifecycle.viewmodel.compose.LocalViewModelStoreOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotSame
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.Decision
import top.qiuli55.flux.mobile.data.Task

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w360dp-h780dp-mdpi")
class ConversationActivityTest {
    @get:Rule val rule = createComposeRule()

    private fun item(id: String, status: String, device: String = "电脑", request: Decision? = null) =
        Task(id = id, description = id, status = status, pendingDecision = request).toV2Conversation(device)

    private val done = item("已结束对话", "completed")
    private val active = item("正在核验", "running")
    private val review = item("需要我决定", "waiting_for_user_decision")
    private var tasks by mutableStateOf(listOf(active, review, done))
    private var selectedDevice by mutableStateOf(ALL_DEVICES)
    private var failure by mutableStateOf<String?>(null)
    private val opened = mutableListOf<String>()

    private fun render() {
        rule.setContent {
            V2HomeScreen(
                device = selectedDevice, connectedDevice = "电脑",
                onDeviceChange = { selectedDevice = it }, conversations = tasks, loading = false,
                error = failure, extraTop = 0.dp, onOpenAssistant = {},
                onOpenConversation = { opened += it.id }, onDeleteConversation = {},
                onNewChat = { error("unexpected create") }, onRefresh = { error("unexpected refresh") },
            )
        }
    }

    @Test fun workspaceSwapDoesNotReuseStateForMatchingTaskIds() {
        fun workspace() = object : ViewModelStoreOwner { override val viewModelStore = ViewModelStore() }
        val first = workspace()
        val second = workspace()
        var owner by mutableStateOf(first)
        lateinit var active: ViewModel
        lateinit var local: Any
        rule.setContent {
            WorkspaceSurface(owner) {
                assertSame(owner, LocalViewModelStoreOwner.current)
                active = viewModel(key = "v2-task-same") { object : ViewModel() {} }
                local = remember { Any() }
            }
        }
        val initial = rule.runOnIdle { active to local }
        rule.runOnIdle { owner = second }
        rule.runOnIdle {
            assertNotSame(initial.first, active)
            assertNotSame(initial.second, local)
            first.viewModelStore.clear()
            second.viewModelStore.clear()
        }
    }

    @Test fun realExecutionAndPendingDecisionsAreCountedOnce() {
        assertEquals(ConversationFilter.ACTIVE, active.activityFilter)
        assertEquals(ConversationFilter.DECISION, review.activityFilter)
        val request = Decision(id = "r1", status = "pending")
        val overlapping = item("t", "running", request = request)
        assertEquals(ConversationFilter.DECISION, overlapping.activityFilter)
        assertEquals("待确认", overlapping.displayStatus(false))
        assertEquals("待确认", overlapping.activityBadge(stale = false).label)
        assertEquals("进行中", active.activityBadge(stale = false).label)
        assertEquals("失败", item("t", "failed").activityBadge(stale = false).label)
        assertEquals("", done.activityBadge(stale = false).label)
        assertEquals("", active.activityBadge(stale = true).label)
        assertEquals("", review.activityBadge(stale = true).label)
        assertEquals("上次同步 · 待确认", overlapping.displayStatus(true))
        listOf("pending", "queued", "unknown", "", "completed", "failed", "cancelled").forEach {
            assertNull(it, item("t", it).activityFilter)
        }
        assertNull(item("t", "completed", request = request).activityFilter)
        assertNull(item("t", "waiting_for_user_decision", request = request.copy(status = "resolved")).activityFilter)
    }

    @Test fun staleApprovalCannotBeAnsweredFromHistoryOrAfterASwitch() {
        val request = Decision(id = "ask-2", status = "pending")
        val task = Task(id = "active", description = "确认请求", status = "running", pendingDecision = request)
        assertEquals(true, task.canAnswerDecision("active", "ask-2"))
        assertEquals(false, task.canAnswerDecision("active", "ask-1"))
        assertEquals(false, task.canAnswerDecision("other", "ask-2"))
        val previous = listOf(
            task.copy(status = "failed"), task.copy(status = "completed"), task.copy(pendingDecision = null),
            task.copy(pendingDecision = request.copy(status = "expired")),
            task.copy(pendingDecision = request.copy(chosen = "允许")),
            task.copy(pendingDecision = request.copy(id = " ")),
            task.copy(decisions = listOf(request.copy(status = "resolved"))),
            task.copy(decisions = listOf(request.copy(resolvedAt = "2026-12-01T01:00:00Z"))),
        )
        previous.forEach {
            assertEquals(false, it.canAnswerDecision("active", "ask-2"))
            assertEquals(false, it.needsUserDecision())
        }
        val waiting = task.copy(status = "waiting_for_user_decision", pendingDecision = null)
        assertEquals(true, waiting.needsUserDecision())
        assertEquals(false, waiting.canAnswerDecision("active", "ask-2"))
        assertNull(item("unknown", "unexpected").status)
    }

    @Test fun filterOpensOnlyChosenChatAndReturnsToAllWhenLastTaskFinishes() {
        render()
        rule.onNodeWithText("打开独立的助理空间").assertIsDisplayed()
        rule.onNodeWithText("待确认 1").performClick()
        rule.onNodeWithText("打开独立的助理空间").assertDoesNotExist()
        rule.onNodeWithText(done.title).assertDoesNotExist()
        rule.onNodeWithText(active.title).assertDoesNotExist()
        rule.onNodeWithText(review.title).performScrollTo().performClick()
        assertEquals(listOf(review.id), opened)
        rule.onNodeWithText("进行中 1").performClick()
        rule.onNodeWithText(review.title).assertDoesNotExist()
        rule.onNodeWithText(active.title).assertIsDisplayed()
        rule.runOnIdle { tasks = listOf(done, review) }
        rule.onNodeWithText("进行中 1").assertDoesNotExist()
        rule.onNodeWithText("打开独立的助理空间").assertIsDisplayed()
        rule.onNodeWithText(done.title).performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("待确认 1").performClick()
        rule.onNodeWithText("待确认 1").performClick()
        rule.onNodeWithText(done.title).performScrollTo().assertIsDisplayed()
        assertEquals(listOf(review.id), opened)
    }

    @Test
    @Config(qualifiers = "w320dp-h600dp-mdpi")
    fun compactFilteredRowStaysAboveNewConversationButton() {
        render()
        rule.onNodeWithText("对话").assertIsDisplayed()
        rule.onNodeWithText("每个想法，都有下文。").assertDoesNotExist()
        val button = rule.onNodeWithText("新建对话").assertIsDisplayed()
        val first = rule.onNodeWithText(review.title).assertIsDisplayed().getBoundsInRoot()
        assertEquals(true, first.bottom <= button.getBoundsInRoot().top)
        val second = rule.onNodeWithText(active.title).assertIsDisplayed().getBoundsInRoot()
        assertEquals(true, second.bottom <= button.getBoundsInRoot().top)
        rule.onNodeWithText("进行中 1").performClick()
        val row = rule.onNodeWithText(active.title).assertIsDisplayed().getBoundsInRoot()
        assertEquals(true, row.bottom <= button.getBoundsInRoot().top)
    }

    @Test fun countsRespectDeviceSearchAndStaleData() {
        tasks = listOf(active, done, item("另一台电脑", "running", "工作站"))
        selectedDevice = "电脑"
        render()
        rule.onNodeWithText("进行中 1").performClick()
        rule.onNodeWithText("另一台电脑").assertDoesNotExist()
        rule.onNodeWithContentDescription("搜索对话").performClick()
        rule.onNode(hasSetTextAction()).performTextInput("已结束")
        rule.onNodeWithText(done.title).performScrollTo().assertIsDisplayed()
        rule.onNodeWithContentDescription("退出搜索").performClick()
        rule.runOnIdle { selectedDevice = ALL_DEVICES; failure = "暂时离线" }
        rule.onNodeWithText("进行中 2").assertIsDisplayed()
        rule.onNodeWithText("刷新失败，显示上次同步结果").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("上次同步").performScrollTo().assertIsDisplayed()
        assertEquals(emptyList<String>(), opened)
    }
}
