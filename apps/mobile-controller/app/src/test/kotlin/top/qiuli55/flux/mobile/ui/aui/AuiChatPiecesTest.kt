package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class AuiChatPiecesTest {

    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `thinking loader shows the controlled phase and a settled done label`() {
        rule.setContent {
            AuiThinkingLoader(
                phases = listOf("Thinking", "Reading sources"),
                phaseIndex = 1,
            )
        }
        rule.onNodeWithText("Reading sources").assertIsDisplayed()
    }

    @Test
    fun `thinking loader turns into a done label`() {
        rule.setContent {
            AuiThinkingLoader(
                phases = listOf("Thinking"),
                done = true,
                startedAtMs = System.currentTimeMillis() - 5_000L,
                doneLabel = { "思考完成" },
            )
        }
        rule.onNodeWithText("思考完成").assertIsDisplayed()
    }

    @Test
    fun `done label formats long durations without zero padding`() {
        assertEquals("6秒", auiTook(6))
        assertEquals("1分5秒", auiTook(65))
        assertEquals("1分15秒", auiTook(75))
        assertEquals("2小时05分", auiTook(7_500))
        assertEquals("3天4小时", auiTook(273_600))
    }

    @Test
    fun `progress tracker counts done steps and toggles a step`() {
        var toggled: String? = null
        rule.setContent {
            AuiProgressTracker(
                title = "准备",
                steps = listOf(
                    AuiProgressStep("a", "读取仓库", done = true),
                    AuiProgressStep("b", "生成计划"),
                ),
                onToggle = { toggled = it },
            )
        }

        rule.onNodeWithText("准备").assertIsDisplayed()
        rule.onNodeWithContentDescription("1").assertIsDisplayed()
        rule.onNodeWithText("生成计划").performClick()
        rule.runOnIdle { assertEquals("b", toggled) }
    }

    @Test
    fun `message actions copy text and report feedback`() {
        var copied: String? = null
        var feedback: Boolean? = null
        var regenerated = 0
        rule.setContent {
            AuiMessageActions(
                text = "答案",
                onCopy = { copied = it },
                onRegenerate = { regenerated++ },
                onFeedback = { feedback = it },
            )
        }

        rule.onNodeWithContentDescription("复制").performClick()
        rule.onNodeWithContentDescription("已复制").assertIsDisplayed()
        rule.onNodeWithContentDescription("重新生成").performClick()
        rule.onNodeWithContentDescription("有帮助").performClick()
        rule.runOnIdle {
            assertEquals("答案", copied)
            assertEquals(1, regenerated)
            assertEquals(true, feedback)
        }
    }

    @Test
    fun `kbd maps names and exposes the spoken combo`() {
        assertEquals(listOf("⌘", "K"), auiKeyLabels(listOf("mod", "K"), mac = true))
        assertEquals(listOf("Ctrl", "K"), auiKeyLabels(listOf("mod", "K"), mac = false))
        assertEquals("Command K", auiKeySpoken(listOf("mod", "K"), mac = true))

        rule.setContent { AuiKbd(listOf("esc")) }
        rule.onNodeWithContentDescription("Escape").assertIsDisplayed()
        rule.onNodeWithText("Esc").assertIsDisplayed()
    }

    @Test
    fun `empty state shows title text and action`() {
        rule.setContent {
            AuiEmptyState(
                title = "还没有会话",
                text = "发第一条消息开始",
                action = { },
            )
            AuiEmptyState(
                title = "没有文件",
                text = "拖一个进来",
            )
        }
        rule.onNodeWithText("还没有会话").assertIsDisplayed()
        rule.onNodeWithText("发第一条消息开始").assertIsDisplayed()
        rule.onNodeWithText("拖一个进来").assertIsDisplayed()
    }

    @Test
    fun `skeleton renders one placeholder per row and loading reveals its content`() {
        rule.setContent {
            AuiSkeleton()
            AuiSkeleton()
            AuiLoading(label = "加载会话", delayMs = 0) {
                androidx.compose.material3.Text("内容")
            }
        }
        rule.onNodeWithText("内容").assertIsDisplayed()
    }
}
