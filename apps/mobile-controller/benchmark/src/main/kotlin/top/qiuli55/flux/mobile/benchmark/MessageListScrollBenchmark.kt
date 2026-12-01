package top.qiuli55.flux.mobile.benchmark

import androidx.benchmark.macro.FrameTimingMetric
import androidx.benchmark.macro.StartupMode
import androidx.benchmark.macro.junit4.MacrobenchmarkRule
import org.junit.Ignore
import org.junit.Rule
import org.junit.Test

/**
 * FE-20：消息列表滚动基准骨架。
 *
 * 等 FE-07 普通单聊页就绪后，用固定长度的会话数据做前后滚动。
 */
@Ignore("等页面就绪")
class MessageListScrollBenchmark {

    @get:Rule
    val benchmarkRule = MacrobenchmarkRule()

    @Test
    fun scrollMessageList() {
        benchmarkRule.measureRepeated(
            packageName = PACKAGE_NAME,
            metrics = listOf(FrameTimingMetric()),
            startupMode = StartupMode.WARM,
            iterations = 5,
        ) {
            pressHome()
            startActivityAndWait()
            // 骨架：先向上翻历史，再向下回到最新消息。
            device.swipe(540, 500, 540, 1700, 20)
            device.swipe(540, 1700, 540, 500, 20)
        }
    }

    private companion object {
        const val PACKAGE_NAME = "top.qiuli55.flux.mobile"
    }
}
