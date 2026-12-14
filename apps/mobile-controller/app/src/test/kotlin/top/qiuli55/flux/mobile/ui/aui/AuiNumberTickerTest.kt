package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class AuiNumberTickerTest {

    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `digits align from the right so ones keep their identity`() {
        val cells = auiTickerCells("99", "100")
        assertEquals(3, cells.size)
        assertEquals(AuiTickerCell.Roll(' ', '1'), cells[0])
        assertEquals(AuiTickerCell.Roll('9', '0'), cells[1])
        assertEquals(AuiTickerCell.Roll('9', '0'), cells[2])
    }

    @Test
    fun `static characters never roll`() {
        val cells = auiTickerCells("12秒", "13秒")
        assertEquals(3, cells.size)
        assertEquals(AuiTickerCell.Roll('1', '1'), cells[0])
        assertEquals(AuiTickerCell.Roll('2', '3'), cells[1])
        assertEquals(AuiTickerCell.Still('秒'), cells[2])
    }

    @Test
    fun `shrinking numbers only keep the remaining columns`() {
        val cells = auiTickerCells("100", "99")
        assertEquals(2, cells.size)
        assertEquals(AuiTickerCell.Roll('0', '9'), cells[0])
        assertEquals(AuiTickerCell.Roll('0', '9'), cells[1])
    }

    @Test
    fun `ticker exposes the formatted value to accessibility`() {
        rule.setContent {
            AuiNumberTicker(value = 42, format = { "$it token" })
        }
        rule.onNodeWithContentDescription("42 token").assertIsDisplayed()
    }

    @Test
    fun `ticker swaps to the new value when it changes`() {
        var value by mutableStateOf(41L)
        rule.setContent {
            AuiNumberTicker(value = value)
        }
        rule.onNodeWithContentDescription("41").assertIsDisplayed()
        rule.runOnIdle { value = 42L }
        rule.mainClock.advanceTimeBy(1_200)
        rule.onNodeWithContentDescription("42").assertIsDisplayed()
    }
}
