package top.qiuli55.flux.mobile.core.designsystem.theme

import androidx.activity.ComponentActivity
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

/**
 * FE-01：切换主题只更换 FluxColors 实例，不重建 Activity（ENGINEERING 5.6.3）。
 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class ThemeSwitchTest {

    @get:Rule
    val rule = createAndroidComposeRule<ComponentActivity>()

    private var mode by mutableStateOf(ThemeMode.LIGHT)

    @Test
    fun `切换深浅主题不重建 Activity`() {
        val activityBefore = rule.activity
        rule.setContent {
            FluxTheme(mode = mode) {
                Text(
                    text = if (FluxTheme.colors.isDark) "dark" else "light",
                    modifier = Modifier.testTag("theme-label"),
                )
            }
        }

        rule.onNodeWithTag("theme-label").assertTextEquals("light")

        rule.runOnIdle { mode = ThemeMode.DARK }
        rule.onNodeWithTag("theme-label").assertTextEquals("dark")

        assertSame(activityBefore, rule.activity)
        assertFalse(rule.activity.isFinishing)
    }

    @Test
    fun `系统栏图标随深浅主题变化`() {
        val light = fluxSystemBarIcons(isDark = false)
        val dark = fluxSystemBarIcons(isDark = true)
        assertTrue(light.lightStatusBarIcons)
        assertTrue(light.lightNavigationBarIcons)
        assertFalse(dark.lightStatusBarIcons)
        assertFalse(dark.lightNavigationBarIcons)
    }

    @Test
    fun `减少动态效果时时长为 0`() {
        var duration = -1
        rule.setContent {
            FluxTheme(mode = ThemeMode.LIGHT) {
                duration = FluxTheme.duration(FluxTheme.motion.state)
            }
        }
        rule.waitForIdle()
        assertEquals(FluxMotionDefault.state, duration)
    }
}
