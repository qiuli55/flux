package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

/**
 * 新建对话选择 Agent 的列表：
 * 保留「运行 N 个任务」，不再展示「负载 N%」——该百分比对用户选择没有帮助。
 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2NewChatSheetTest {

    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `agent row keeps running count but drops load percent`() {
        val agent = V2Agent(
            id = "codex-agent",
            name = "codex-agent",
            role = "编码 Agent",
            load = 73,
            running = 4,
            tint = Color.Black,
            runtime = "codex",
        )
        rule.setContent {
            NewChatSheet(
                device = "本机",
                options = listOf(V2AgentOption(agent, listOf(V2ModelOption("gpt-native")))),
                onPick = {},
                onDismiss = {},
            )
        }

        rule.onNodeWithText("codex-agent").assertIsEnabled()
        rule.onNodeWithText("编码 Agent · 运行 4 个任务").assertIsDisplayed()
        rule.onNodeWithText("73 %").assertDoesNotExist()
        rule.onNodeWithText("负载").assertDoesNotExist()
    }

    @Test
    fun sdkNotReadyCannotStartChat() {
        val agent = V2Agent(
            id = "codex-agent", name = "codex-agent", role = "编码 Agent",
            load = 0, running = 0, tint = Color.Black, runtime = "codex", sdkReady = false,
        )
        rule.setContent {
            NewChatSheet(
                device = "本机", options = listOf(V2AgentOption(agent, emptyList())),
                onPick = { error("unexpected agent selection") }, onDismiss = {},
            )
        }
        rule.onNodeWithText("请在电脑的「能力资源」接入 Agent 后刷新").assertIsDisplayed()
        rule.onNodeWithText("codex-agent").assertIsNotEnabled()
    }

    @Test
    fun loadingErrorRetryAndAnEmptyDirectoryHaveDistinctStates() {
        val loading = mutableStateOf(true)
        val notice = mutableStateOf<String?>(null)
        var retries = 0
        rule.setContent {
            NewChatSheet(
                device = "本机", options = emptyList(), onPick = { error("unexpected agent selection") },
                onDismiss = {}, agentsLoading = loading.value, agentsError = notice.value, onRetry = { retries++ },
            )
        }
        rule.onNodeWithText("正在读取 Agent 列表…").assertIsDisplayed()
        rule.onNodeWithText("请在电脑的「能力资源」接入 Agent 后刷新").assertDoesNotExist()
        rule.onNodeWithText("重新读取 Agent").assertDoesNotExist()
        rule.runOnIdle {
            loading.value = false
            notice.value = "暂时无法读取 Agent 列表"
        }
        rule.onNodeWithText("暂时无法读取 Agent 列表").assertIsDisplayed()
        rule.onNodeWithText("请在电脑的「能力资源」接入 Agent 后刷新").assertDoesNotExist()
        rule.onNodeWithText("重新读取 Agent").assertIsDisplayed().performClick()
        rule.runOnIdle {
            assertEquals(1, retries)
            notice.value = null
        }
        rule.onNodeWithText("请在电脑的「能力资源」接入 Agent 后刷新").assertIsDisplayed()
    }
}
