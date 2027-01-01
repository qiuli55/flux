package top.qiuli55.flux.mobile.ui.v2

import androidx.activity.compose.LocalOnBackPressedDispatcherOwner
import androidx.activity.OnBackPressedDispatcher
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.Decision
import top.qiuli55.flux.mobile.data.DecisionOption
import top.qiuli55.flux.mobile.data.Task

private val question = Decision(
    id = "pick", question = "索引怎么加？", status = "pending",
    options = listOf(
        DecisionOption("加索引", "改动最小", "查询变快", recommended = true),
        DecisionOption("改表结构", "需要迁移", "需停机"),
    ),
)

private fun waiting(request: Decision = question) =
    Task(id = "task", status = "waiting_for_user_decision", pendingDecision = request)

class ChoiceGuardTest {
    @Test fun onlyTheReviewedQuestionInThisTaskAcceptsAnExactOptionOrAnExplicitRejection() {
        val t = waiting()
        assertTrue(t.canSubmitChoice("task", question, "改表结构"))
        assertTrue(t.canSubmitChoice("task", question, null))
        assertFalse(t.canSubmitChoice("other", question, "加索引"))
        assertFalse(t.canSubmitChoice("task", question, "不存在"))
        assertFalse(t.canSubmitChoice("task", question, " 加索引"))
        assertFalse(t.canSubmitChoice("task", question.copy(id = "old"), null))
        assertFalse(t.canSubmitChoice("task", question.copy(context = "原说明"), "加索引"))
        assertFalse(t.canSubmitChoice("task", question.copy(options = question.options.reversed()), "加索引"))
    }

    @Test fun commandsAndProtectedAccessCannotUseTheOrdinaryChoiceUi() {
        for (kind in listOf("protected_access", "high_risk_command", "future_permission")) {
            val typed = question.copy(kind = kind)
            assertNull(waiting(typed).currentChoice("task"))
            assertNull(waiting().copy(decisions = listOf(typed)).currentChoice("task"))
        }
        assertNull(waiting(question.copy(options = listOf(DecisionOption("允许"), DecisionOption("拒绝")))).currentChoice("task"))
    }

    @Test fun noPromptForStaleResolvedOrMalformedOptions() {
        assertNull(waiting().copy(status = "completed").currentChoice("task"))
        assertNull(waiting().copy(decisions = listOf(question.copy(status = "rejected"))).currentChoice("task"))
        for (bad in listOf(
            question.copy(id = " "), question.copy(status = "resolved"), question.copy(chosen = "加索引"),
            question.copy(question = " "), question.copy(options = emptyList()), question.copy(options = question.options.take(1)),
            question.copy(options = List(7) { DecisionOption("选项$it") }),
            question.copy(options = question.options + DecisionOption("改表结构")),
            question.copy(options = question.options + DecisionOption("拒绝全部")),
            question.copy(options = question.options + DecisionOption(" ")),
        )) assertNull(waiting(bad).currentChoice("task"))
    }
}

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w320dp-h640dp-mdpi")
class ChoicePromptTest {
    @get:Rule val rule = createComposeRule()
    private var pending by mutableStateOf<Decision?>(question)
    private var workspace by mutableStateOf("one")
    private var busy by mutableStateOf(false)
    private val submitted = mutableListOf<Pair<Decision, String?>>()
    private lateinit var back: OnBackPressedDispatcher

    private var failed by mutableStateOf(false)
    private var retries = 0

    private fun render() {
        rule.setContent {
            back = checkNotNull(LocalOnBackPressedDispatcherOwner.current).onBackPressedDispatcher
            Box(Modifier.fillMaxSize()) {
                V2ChatScreen(
                    chat = V2ChatState(conversationId = "task", title = "索引变更", device = "工作电脑",
                        agentId = "arch", model = "m", permissionMode = "normal"),
                    messages = emptyList(), locked = failed, showHandoff = false,
                    notice = if (failed) "读取失败" else null,
                    onRetryLoad = if (failed) ({ retries++; failed = false }) else null,
                    extraTop = 0.dp, onBack = {}, onDelete = {}, onOpenAgentPicker = {},
                    onSend = { error("choosing must never send a text message") },
                    draftScopeKey = workspace, initialDraft = "别丢掉我",
                    pendingChoice = pending, approvalBusy = busy,
                    onChoose = { decision, label -> submitted.add(decision to label) },
                )
            }
        }
        rule.waitForIdle()
    }

    private fun open() = rule.onNodeWithText("查看方案").assertIsDisplayed().performClick()

    @Test fun recommendationIsOptionalAndSwitchingSelectionSendsOnlyAfterConfirmation() {
        render()
        open()
        rule.onNodeWithText("推荐").assertIsDisplayed()
        rule.onNodeWithText("加索引").assertIsNotSelected()
        rule.onNodeWithText("确认选择").assertIsNotEnabled()
        rule.onNodeWithText("加索引").performClick().assertIsSelected()
        rule.onNodeWithText("改表结构").performScrollTo().performClick().assertIsSelected()
        rule.onNodeWithText("加索引").assertIsNotSelected()
        rule.onNodeWithText("需停机", substring = true).assertIsDisplayed()
        assertTrue(submitted.isEmpty())
        rule.onNodeWithText("确认选择").assertIsEnabled().performClick()
        rule.onNodeWithText("确认选择").assertDoesNotExist()
        assertEquals(listOf(question to "改表结构"), submitted)
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("别丢掉我")
    }

    @Test fun rejectingAllIsDistinctFromCancellingAndRequiresConfirmation() {
        render()
        open()
        rule.onNodeWithText("拒绝全部").performScrollTo().performClick()
        rule.onNodeWithText("取消").performClick()
        assertTrue(submitted.isEmpty())
        open()
        rule.onNodeWithText("确认选择").assertIsNotEnabled()
        rule.onNodeWithText("拒绝全部").performScrollTo().performClick()
        assertTrue(submitted.isEmpty())
        rule.onNodeWithText("确认拒绝").performClick()
        rule.waitForIdle()
        assertEquals(listOf(question to null), submitted)
    }

    @Test fun backClosesOnlyTheSheetAndBusyPreventsWrites() {
        render()
        open()
        rule.onNodeWithText("加索引").performClick()
        rule.runOnIdle { busy = true }
        rule.onNodeWithText("确认选择").assertIsNotEnabled()
        rule.runOnIdle { back.onBackPressed() }
        rule.onNodeWithText("选择方案").assertDoesNotExist()
        rule.onNodeWithText("查看方案").assertIsNotEnabled()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("别丢掉我")
        assertTrue(submitted.isEmpty())
    }

    @Test fun scopeOrQuestionChangeAndRemoteAnswerDiscardTheOldSelection() {
        render()
        open()
        rule.onNodeWithText("加索引").performClick()
        rule.runOnIdle { workspace = "two" }
        rule.onNodeWithText("选择方案").assertDoesNotExist()
        open()
        rule.onNodeWithText("确认选择").assertIsNotEnabled()
        rule.onNodeWithText("改表结构").performScrollTo().performClick()
        rule.runOnIdle { pending = question.copy(context = "已更新") }
        rule.onNodeWithText("选择方案").assertDoesNotExist()
        open()
        rule.onNodeWithText("确认选择").assertIsNotEnabled()
        rule.runOnIdle { pending = null }
        rule.onNodeWithText("查看方案").assertDoesNotExist()
        rule.onNodeWithText("选择方案").assertDoesNotExist()
        assertTrue(submitted.isEmpty())
    }

    @Test fun firstReadFailureOffersRetryWithoutSendingOrDiscardingTheDraft() {
        failed = true
        pending = null
        render()
        rule.onNodeWithText("正在加载对话…").assertDoesNotExist()
        rule.onNodeWithText("重新加载").assertIsDisplayed().performClick()
        rule.onNodeWithText("重新加载").assertDoesNotExist()
        assertEquals(1, retries)
        assertTrue(submitted.isEmpty())
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("别丢掉我")
    }

    @Test fun sixLongOptionsScrollIndependentlyOfTheFooterOnSmallScreens() {
        pending = question.copy(options = List(6) {
            DecisionOption("候选方案 $it", description = "请先核对方案的影响。".repeat(15))
        })
        render()
        open()
        rule.onNodeWithText("候选方案 5").performScrollTo().assertIsDisplayed().performClick()
        val primary = rule.onNodeWithText("确认选择").assertIsDisplayed().assertIsEnabled()
        val cancel = rule.onNodeWithText("取消").assertIsDisplayed()
        assertTrue(primary.getBoundsInRoot().left >= cancel.getBoundsInRoot().right)
        primary.performClick()
        rule.waitForIdle()
        assertEquals("候选方案 5", submitted.single().second)
    }
}
