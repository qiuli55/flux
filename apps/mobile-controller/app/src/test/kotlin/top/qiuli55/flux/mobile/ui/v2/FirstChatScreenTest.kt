package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w360dp-h720dp-mdpi")
class FirstChatScreenTest {
    @get:Rule val rule = createComposeRule()

    @Test fun singleActionTracksReadinessAndDismissalSurvivesRemount() {
        val step = mutableStateOf(FirstChatStep.Connect)
        val generation = mutableStateOf(1)
        var starts = 0
        var refreshes = 0
        rule.setContent {
            key(generation.value) {
                V2HomeScreen(
                    device = ALL_DEVICES, connectedDevice = "Flux",
                    onDeviceChange = {}, conversations = emptyList(), loading = false,
                    error = null, extraTop = 0.dp, onOpenAssistant = {},
                    onOpenConversation = {}, onDeleteConversation = {},
                    onNewChat = { starts++ }, onRefresh = { error("unexpected reload") },
                    nextStep = step.value, onRetryAgents = { refreshes++ },
                )
            }
        }

        val fab = rule.onNodeWithContentDescription("新建单聊")
        fab.assertDoesNotExist()
        rule.onNodeWithText("刷新 Agent").performScrollTo().performClick()
        rule.runOnIdle {
            assertEquals(0, starts)
            assertEquals(1, refreshes)
            step.value = FirstChatStep.Start
        }
        rule.onNodeWithText("刷新 Agent").assertDoesNotExist()
        rule.onNodeWithText("新建对话").performScrollTo().performClick()
        rule.runOnIdle { assertEquals(1, starts) }
        rule.onNodeWithContentDescription("关闭新手提示").performScrollTo().performClick()
        rule.onNodeWithText(FirstChatStep.Start.message).assertDoesNotExist()
        fab.assertIsDisplayed()
        rule.runOnIdle { generation.value++ }
        rule.onNodeWithContentDescription("关闭新手提示").assertDoesNotExist()
        fab.assertIsDisplayed().performClick()
        rule.runOnIdle {
            assertEquals(2, starts)
            assertEquals(1, refreshes)
        }
    }
}
