package top.qiuli55.flux.mobile.core.designsystem.component.button

import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assert
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.core.designsystem.component.composer.FluxComposerSendButton
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode

/** FE-01：按钮禁用态必须可被无障碍服务识别，并给出原因。 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class FluxButtonSemanticsTest {

    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `禁用按钮暴露 disabled 与原因`() {
        rule.setContent {
            FluxTheme(mode = ThemeMode.LIGHT) {
                FluxButton(text = "保存", onClick = {}, enabled = false)
            }
        }

        rule.onNodeWithText("保存")
            .assertIsNotEnabled()
            .assert(SemanticsMatcher.expectValue(SemanticsProperties.StateDescription, "不可用"))
    }

    @Test
    fun `可用按钮可点击`() {
        rule.setContent {
            FluxTheme(mode = ThemeMode.LIGHT) {
                FluxButton(text = "继续", onClick = {})
            }
        }
        rule.onNodeWithText("继续").assertIsEnabled()
    }

    @Test
    fun `发送按钮禁用时说明原因`() {
        rule.setContent {
            FluxTheme(mode = ThemeMode.LIGHT) {
                FluxComposerSendButton(canSend = false, onClick = {})
            }
        }
        rule.onNodeWithContentDescription("发送")
            .assertIsNotEnabled()
            .assert(
                SemanticsMatcher.expectValue(
                    SemanticsProperties.StateDescription,
                    "不可用，请先输入内容",
                )
            )
    }
}
