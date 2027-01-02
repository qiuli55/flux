package top.qiuli55.flux.mobile.core.designsystem.component.nav

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsSelected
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
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode

/** FE-01：底部导航三项文案、切换回调与选中语义。 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class FluxBottomNavTest {

    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `渲染对话创作我的三项并支持切换`() {
        var selected by mutableStateOf(FluxBottomTab.Chat)
        rule.setContent {
            FluxTheme(mode = ThemeMode.LIGHT) {
                FluxBottomNav(
                    selected = selected,
                    onSelected = { selected = it },
                    hasUnreadOnMe = true,
                )
            }
        }

        rule.onNodeWithText("对话").assertIsSelected()
        rule.onNodeWithText("创作").assertIsNotSelected()
        rule.onNodeWithText("我的").assertIsNotSelected()

        rule.onNodeWithContentDescription("创作").performClick()
        assertEquals(FluxBottomTab.Create, selected)

        rule.onNodeWithContentDescription("创作").assertIsSelected()
        rule.onNodeWithText("对话").assertIsNotSelected()

        // 「我的」有未读时，描述里带提醒。
        rule.onNodeWithContentDescription("我的，有未读提醒").assertIsNotSelected()
    }
}
