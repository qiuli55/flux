package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode
import top.qiuli55.flux.mobile.data.ClaudeAccountStatus
import top.qiuli55.flux.mobile.data.CodexAccountStatus
import top.qiuli55.flux.mobile.data.SubscriptionProfile
import top.qiuli55.flux.mobile.data.SubscriptionRuntime

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2SubscriptionScreenTest {

    @get:Rule
    val rule = createComposeRule()

    private var refreshCount = 0

    private fun render() {
        refreshCount = 0
        rule.setContent {
            FluxTheme(mode = ThemeMode.DARK) {
                SubscriptionsScreen(
                    codexAccount = CodexAccountStatus(loggedIn = true),
                    claudeAccount = ClaudeAccountStatus(loggedIn = false),
                    extraTop = 0.dp,
                    showBack = true,
                    onBack = {},
                    onRefresh = { refreshCount += 1 },
                    profiles = mapOf(
                        SubscriptionRuntime.CODEX to listOf(
                            SubscriptionProfile(
                                id = "work",
                                name = "工作订阅账号",
                                models = listOf("GPT-6.3", "GPT-6.2"),
                                loggedIn = true,
                            ),
                        ),
                        SubscriptionRuntime.CLAUDE to emptyList(),
                    ),
                )
            }
        }
    }

    @Test
    fun `provider cards separate account names models and states`() {
        render()

        rule.onNodeWithText("订阅来源").assertIsDisplayed()
        rule.onNodeWithText("工作订阅账号").assertIsDisplayed()
        rule.onNodeWithText("GPT-6.3 · GPT-6.2").assertIsDisplayed()
        rule.onNodeWithText("账号配置 · 1").assertIsDisplayed()
        rule.onNodeWithText("电脑端还没有添加账号配置").assertIsDisplayed()
    }

    @Test
    fun `header refresh invokes the existing refresh action`() {
        render()

        rule.onNodeWithContentDescription("刷新账号").performClick()

        assertEquals(1, refreshCount)
    }
}