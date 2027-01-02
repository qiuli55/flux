package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.Color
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
import top.qiuli55.flux.mobile.core.designsystem.component.nav.FluxBottomNav
import top.qiuli55.flux.mobile.core.designsystem.component.nav.FluxBottomTab
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode
import top.qiuli55.flux.mobile.data.Artifact

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class PaperAppScreenTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `app theme provides the warm paper palette and Chinese navigation`() {
        var canvas: Color? = null
        var accent: Color? = null
        var selected = FluxBottomTab.Chat

        rule.setContent {
            FluxV2Theme(mode = ThemeMode.LIGHT) {
                val colors = FluxTheme.colors
                SideEffect {
                    canvas = colors.canvas
                    accent = V2Colors.accent
                }
                Column {
                    FluxBottomNav(FluxBottomTab.Chat, { selected = it })
                }
            }
        }

        rule.onNodeWithText("对话").assertIsDisplayed()
        rule.onNodeWithText("创作").assertIsDisplayed().performClick()
        rule.onNodeWithText("我的").assertIsDisplayed()
        assertEquals(FluxBottomTab.Create, selected)
        assertEquals(Color(0xFFF5F1EA), canvas)
        assertEquals(Color(0xFFAE4535), accent)
    }

    @Test
    fun `paper creations can open an existing business document`() {
        var opened: String? = null
        val document = Artifact(id = "doc-42", type = "doc", title = "发布计划", summary = "现有文档内容")

        rule.setContent {
            FluxV2Theme(mode = ThemeMode.DARK) {
                ArtifactsScreen(
                    state = ArtifactsState(artifacts = listOf(document)),
                    extraTop = 0.dp,
                    showBack = false,
                    onBack = {},
                    onReload = {},
                    onFilter = {},
                    onOpenArtifact = { opened = it },
                    onOpenDesign = {},
                    onCreate = { _, _ -> },
                    onOpenDesignStudio = {},
                    onDismissMessages = {},
                )
            }
        }

        rule.onNodeWithText("发布计划").assertIsDisplayed().performClick()
        assertEquals("doc-42", opened)
    }
}
