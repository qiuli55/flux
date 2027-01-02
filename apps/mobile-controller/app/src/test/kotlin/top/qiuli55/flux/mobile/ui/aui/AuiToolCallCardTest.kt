package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class AuiToolCallCardTest {

    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `duration formatting follows the affectui stopwatch`() {
        assertEquals("850ms", auiFormatDuration(850, live = false))
        assertEquals("1.2秒", auiFormatDuration(1_234, live = true))
        assertEquals("0.0秒", auiFormatDuration(0, live = true))
        assertEquals("1分05秒", auiFormatDuration(65_000, live = false))
        assertEquals("1小时02分", auiFormatDuration(3_720_000, live = false))
        assertEquals("1天2小时", auiFormatDuration(93_600_000, live = false))
    }

    @Test
    fun `card starts collapsed and opens arguments and result on tap`() {
        rule.setContent {
            AuiToolCallCard(
                title = "read_file",
                summary = "src/api.ts",
                status = AuiToolStatus.SUCCESS,
                args = "{\"path\":\"src/api.ts\"}",
                result = "42 行",
            )
        }

        rule.onNodeWithText("read_file").assertIsDisplayed()
        rule.onNodeWithText("src/api.ts").assertIsDisplayed()
        rule.onNodeWithText("参数").assertDoesNotExist()

        rule.onNodeWithText("read_file").performClick()
        rule.onNodeWithText("参数").assertIsDisplayed()
        rule.onNodeWithText("结果").assertIsDisplayed()
        rule.onNodeWithText("42 行").assertIsDisplayed()
    }

    @Test
    fun `running status shows a live timer and success swaps to the final duration`() {
        var status by mutableStateOf(AuiToolStatus.RUNNING)
        rule.setContent {
            AuiToolCallCard(
                title = "grep",
                status = status,
                startedAtMs = System.currentTimeMillis() - 1_500L,
                durationMs = 2_400L,
            )
        }

        // 运行中：计时到十分之一秒（不锁死具体数值，避免测试时钟抖动）
        rule.onNodeWithText("秒", substring = true).assertIsDisplayed()

        rule.runOnIdle { status = AuiToolStatus.SUCCESS }
        rule.waitForIdle()
        rule.onNodeWithText("2.4秒").assertIsDisplayed()
    }

    @Test
    fun `failed card opens itself and offers retry`() {
        var retries = 0
        rule.setContent {
            AuiToolCallCard(
                title = "shell",
                status = AuiToolStatus.ERROR,
                error = "exit status 1",
                args = "npm run build",
                onRetry = { retries++ },
            )
        }

        rule.onNodeWithText("exit status 1").assertIsDisplayed()
        rule.onNodeWithText("重试").performClick()
        rule.runOnIdle { assertEquals(1, retries) }
    }

    @Test
    fun `group header folds cards and reports failed count`() {
        var expanded by mutableStateOf(false)
        rule.setContent {
            AuiToolCallGroup(
                title = "调用了 2 个工具",
                expanded = expanded,
                onExpandedChange = { expanded = it },
                failedCount = 1,
            ) {
                AuiToolCallCard(title = "read_file", status = AuiToolStatus.SUCCESS)
            }
        }

        rule.onNodeWithText("调用了 2 个工具").assertIsDisplayed()
        rule.onNodeWithText("· 1 失败").assertIsDisplayed()
        rule.onNodeWithText("read_file").assertDoesNotExist()

        rule.onNodeWithText("调用了 2 个工具").performClick()
        rule.onNodeWithText("read_file").assertIsDisplayed()
    }

    @Test
    fun `running card keeps a one line header and stdout preview`() {
        rule.setContent {
            AuiToolCallCard(
                title = "npm run dev",
                status = AuiToolStatus.RUNNING,
                command = true,
                previewLines = listOf("ready in 320ms", "listening on :3000"),
                previewOverflow = "… 共 4 行",
            )
        }

        rule.onNodeWithText("npm run dev").assertIsDisplayed()
        rule.onNodeWithText("listening on :3000").assertIsDisplayed()
        rule.onNodeWithText("… 共 4 行").assertIsDisplayed()
    }
}
