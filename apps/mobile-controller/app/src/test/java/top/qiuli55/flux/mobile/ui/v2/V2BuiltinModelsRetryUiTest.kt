package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.BuiltinModel
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.BuiltinOffer

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2BuiltinModelsRetryUiTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun retryKeepsMenuOpenAndReadyCatalogCanRefreshWithoutSelectingAPaidModel() {
        val offer = BuiltinOffer("GLM-5.4", "na_test", "v1", "测试模型")
        val status = BuiltinModelStatus(
            state = "ready",
            models = listOf(BuiltinModel(offer.model, offer.label)),
        )
        var failed by mutableStateOf(true)
        var refreshes = 0
        var selections = 0
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(null, "切换模型测试", "本机", "codex", "native"),
                messages = emptyList(),
                extraTop = 0.dp,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                showHandoff = false,
                modelOptions = builtinModelChoices(
                    status, if (failed) emptyList() else listOf(offer), directoryError = failed,
                ),
                onRefreshModels = { refreshes++ },
                onSwitchModel = { selections++ },
            )
        }
        val menu = rule.onNodeWithTag(V2ComposerTags.MODEL_MENU)
        val row = V2ComposerTags.MODEL_MENU_ROW_PREFIX
        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).performClick()
        rule.onNodeWithTag(row + "flux-builtin|flux:builtin").assertIsDisplayed().performClick()
        menu.assertIsDisplayed()
        rule.runOnIdle {
            assertEquals(1, refreshes)
            assertEquals(0, selections)
            failed = false
        }
        rule.onNodeWithTag(row + "GLM-5.4|flux:newapi").assertIsDisplayed()
        rule.onNodeWithText("刷新内置模型").assertIsDisplayed().performClick()
        menu.assertIsDisplayed()
        rule.runOnIdle {
            assertEquals(2, refreshes)
            assertEquals(0, selections)
        }
    }

    @Test
    fun searchExcludesRetiredAndFreeGatewayRowsButKeepsUserKeys() {
        val offers = listOf("Kimi-K3.1-Pro", "Kimi-K2.8-Preview", "GLM-5-Free", "gpt-6.3-astra", "claude-opus-5-5").map {
            BuiltinOffer(it, "na_$it", "r1")
        }
        val choices = builtinModelChoices(null, emptyList(), directoryError = true, loading = true,
            confirmed = offers) + V2ModelOption("GLM-5-Free", keyId = "own-key", sourceLabel = "自己的密钥")
        var picked: V2ModelOption? = null
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(null, "切换模型测试", "本机", "codex", "native"),
                messages = emptyList(), extraTop = 0.dp, onBack = {}, onDelete = {},
                onOpenAgentPicker = {}, onSend = {}, showHandoff = false,
                modelOptions = choices, onSwitchModel = { picked = it },
            )
        }
        val row = V2ComposerTags.MODEL_MENU_ROW_PREFIX
        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).performClick()
        rule.onNodeWithTag(row + "Kimi-K3.1-Pro|flux:newapi").assertIsDisplayed()
        rule.onNodeWithTag(row + "Kimi-K2.8-Preview|flux:newapi").assertDoesNotExist()
        rule.onNodeWithTag(row + "gpt-6.3-astra|flux:newapi").assertDoesNotExist()
        rule.onNodeWithTag(row + "claude-opus-5-5|flux:newapi").assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.MODEL_SEARCH).performTextInput("Free")
        rule.onNodeWithTag(row + "GLM-5-Free|flux:newapi").assertDoesNotExist()
        rule.onNodeWithTag(row + "GLM-5-Free|own-key").assertIsDisplayed().performClick()
        rule.runOnIdle { assertEquals("own-key", picked?.keyId) }
    }

    @Test
    fun signedInAccountCanRetryBeforeFirstStatusAndCannotResubmitWhileLoading() {
        var loading by mutableStateOf(false)
        var refreshes = 0
        rule.setContent {
            FluxTheme(mode = ThemeMode.DARK) {
                SubscriptionsScreen(
                    codexAccount = null,
                    claudeAccount = null,
                    extraTop = 0.dp,
                    showBack = true,
                    onBack = {},
                    profiles = emptyMap(),
                    account = AccountSession(username = "tester", accessToken = "fixture"),
                    builtinStatus = null,
                    builtinLoading = loading,
                    onRefreshBuiltin = {
                        refreshes++
                        loading = true
                    },
                )
            }
        }
        val refresh = rule.onNodeWithText("刷新状态")
        refresh.assertIsDisplayed().performClick()
        refresh.assertIsNotEnabled()
        rule.runOnIdle { assertEquals(1, refreshes) }
    }
}
