package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode
import top.qiuli55.flux.mobile.data.ClaudeAccountStatus
import top.qiuli55.flux.mobile.data.CodexAccountStatus
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.BuiltinActionLinks
import top.qiuli55.flux.mobile.data.BuiltinModel
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.SubscriptionProfile
import top.qiuli55.flux.mobile.data.SubscriptionRuntime

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2SubscriptionScreenTest {

    @get:Rule
    val rule = createComposeRule()

    private fun render() {
        rule.setContent {
            FluxTheme(mode = ThemeMode.DARK) {
                SubscriptionsScreen(
                    codexAccount = CodexAccountStatus(loggedIn = true),
                    claudeAccount = ClaudeAccountStatus(loggedIn = false),
                    extraTop = 0.dp,
                    showBack = true,
                    onBack = {},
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
                    account = AccountSession(username = "tester"),
                    builtinStatus = BuiltinModelStatus(
                        state = "ready",
                        balanceMinor = 0,
                        currency = "CNY",
                        observedAt = "2026-12-22T00:00:00Z",
                        models = listOf(BuiltinModel("gpt-test", "GPT Test")),
                        availableActions = listOf("recharge", "usage_records"),
                        actionLinks = BuiltinActionLinks(
                            recharge = "https://flux.example/recharge",
                            usageRecords = "https://flux.example/usage",
                        ),
                    ),
                )
            }
        }
    }

    @Test
    fun `provider cards separate account names models and states`() {
        render()

        rule.onNodeWithText("订阅来源").assertIsDisplayed()
        rule.onNodeWithText("工作订阅账号").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("GPT-6.3 · GPT-6.2").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("账号配置 · 1").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("电脑端还没有添加账号配置").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun `header has no manual account refresh action`() {
        render()

        rule.onNodeWithText("刷新账号").assertDoesNotExist()
    }

    @Test
    fun `builtin account shows real zero balance and declared actions`() {
        render()

        rule.onNodeWithText("Flux 内置模型").assertIsDisplayed()
        rule.onNodeWithText("¥0").assertIsDisplayed()
        rule.onNodeWithText("额度不足").assertIsDisplayed()
        rule.onNodeWithText("充值").assertIsDisplayed()
        rule.onNodeWithText("消费记录").assertIsDisplayed()
    }
}
