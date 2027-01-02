package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.ChangeVerification
import top.qiuli55.flux.mobile.data.TaskRunSummary

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2TaskEventCardsTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `verified rollback evidence is expandable and the repair action uses its change id`() {
        val receipt = ProposalResultCardData(
            id = "batch-failed",
            result = ProposalResult.FAILED_RESTORED,
            fileCount = 1,
            verification = ChangeVerification(output = "expected 1, got 2"),
            repairId = "change-a",
        )
        val repairRequests = mutableListOf<String>()
        val sentMessages = mutableListOf<String>()
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task",
                    title = "task repair",
                    device = "desktop",
                    agentId = "codex",
                    model = "test-model",
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = { sentMessages += it },
                proposalCards = listOf(receipt),
                onRepairProposal = { repairRequests += it },
                showHandoff = false,
            )
        }

        rule.onNodeWithText("验证失败，已恢复文件").assertIsDisplayed()
        rule.onNodeWithText("expected 1, got 2").assertDoesNotExist()
        rule.onNodeWithText("查看验证详情").performClick()
        rule.onNodeWithText("expected 1, got 2").assertIsDisplayed()
        rule.onNodeWithText("在此对话中续修").performClick()
        assertEquals(listOf("change-a"), repairRequests)
        assertEquals(emptyList<String>(), sentMessages)
    }

    @Test
    fun `interrupted run without persisted assistant prose links to trace once`() {
        val opened = mutableListOf<String>()
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task",
                    title = "task interrupt",
                    device = "desktop",
                    agentId = "codex",
                    model = "test-model",
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                runSummaries = mapOf("run-a" to TaskRunSummary(runId = "run-a", status = "interrupted")),
                currentRunId = "run-a",
                onOpenRunTrace = { opened += it },
                showHandoff = false,
            )
        }

        rule.onNodeWithText("执行已中断").assertIsDisplayed()
        rule.onNodeWithText("查看执行详情").performClick()
        assertEquals(listOf("run-a"), opened)
    }
}
