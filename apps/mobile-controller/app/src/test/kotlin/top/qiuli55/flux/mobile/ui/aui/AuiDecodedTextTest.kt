package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.core.designsystem.theme.LocalReduceMotion

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class AuiDecodedTextTest {

    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `decode preserves length and whitespace and converges to target`() {
        val random = Random(7)
        val text = "npm run build"
        val start = auiDecodeText(text, 0f, random)
        assertEquals(text.length, start.length)
        assertEquals(' ', start[3])
        assertEquals(' ', start[7])
        assertNotEquals(text, start)

        val half = auiDecodeText(text, .5f, random)
        val fixed = (.5f * text.length).toInt()
        assertEquals(text.substring(0, fixed), half.substring(0, fixed))
        assertEquals(text, auiDecodeText(text, 1f, random))
    }

    @Test
    fun `scramble keeps character class`() {
        val random = Random(3)
        repeat(20) { assertTrue(auiScrambleChar('7', random).isDigit()) }
        repeat(20) { assertTrue(auiScrambleChar('x', random) in 'a'..'z') }
        repeat(20) { assertTrue(auiScrambleChar('Q', random) in 'A'..'Z') }
        assertEquals('\n', auiScrambleChar('\n', random))
    }

    @Test
    fun `decoded text shows target immediately when reduce motion is on`() {
        rule.setContent {
            CompositionLocalProvider(LocalReduceMotion provides true) {
                AuiDecodedText(text = "正在读取文件")
            }
        }
        rule.onNodeWithText("正在读取文件").assertIsDisplayed()
    }

    @Test
    fun `decoded text scrambles first then settles after the decode duration`() {
        rule.mainClock.autoAdvance = false
        rule.setContent {
            CompositionLocalProvider(LocalReduceMotion provides false) {
                AuiDecodedText(text = "npm run build")
            }
        }
        rule.waitForIdle()
        rule.onNodeWithText("npm run build").assertDoesNotExist()

        rule.mainClock.advanceTimeBy(500)
        rule.waitForIdle()
        rule.onNodeWithText("npm run build").assertIsDisplayed()
    }

    @Test
    fun `shimmer text keeps target text active and idle`() {
        rule.setContent {
            AuiShimmerText(text = "Working…", active = true)
            AuiShimmerText(text = "Done", active = false)
        }
        rule.onNodeWithText("Working…").assertIsDisplayed()
        rule.onNodeWithText("Done").assertIsDisplayed()
    }
}
