package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import top.qiuli55.flux.mobile.core.designsystem.component.nav.FluxBottomNav
import top.qiuli55.flux.mobile.core.designsystem.component.nav.FluxBottomTab
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode
import top.qiuli55.flux.mobile.data.Artifact
import top.qiuli55.flux.mobile.data.DesignNode
import top.qiuli55.flux.mobile.data.DesignPreview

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

    @Test
    @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun `tall design artwork stays inside the thumbnail viewport`() {
        val outside = Color(0xFF27211D)
        val artwork = Color(0xFFFF58BD)
        val preview = DesignPreview(
            w = 390f,
            h = 844f,
            bg = "#FF58BD",
            nodes = listOf(DesignNode(id = "background", type = "rect", w = 390f, h = 844f, fill = "#FF58BD")),
        )

        rule.setContent {
            Box(Modifier.size(220.dp, 300.dp).background(outside).testTag("cover-test")) {
                DesignCoverPreview(
                    modifier = Modifier.align(Alignment.Center).size(120.dp, 96.dp),
                    preview = preview,
                    bg = null,
                )
            }
        }

        val pixels = rule.onNodeWithTag("cover-test").captureToImage().toPixelMap()
        val middle = pixels.width / 2
        // A 390 × 844 design cropped to this wide slot used to paint over both neighbors.
        assertEquals(outside, pixels[middle, pixels.height / 6])
        assertEquals(artwork, pixels[middle, pixels.height / 2])
        assertEquals(outside, pixels[middle, pixels.height * 5 / 6])
    }
}
