package top.qiuli55.flux.mobile.benchmark

import androidx.benchmark.macro.FrameTimingMetric
import androidx.benchmark.macro.StartupMode
import androidx.benchmark.macro.junit4.MacrobenchmarkRule
import org.junit.Ignore
import org.junit.Rule
import org.junit.Test

/**
 * FE-20：`chat/home` 滚动基准骨架。
 *
 * 等 FE-06 对话一级页就绪后补上目标节点与滚动距离。
 */
@Ignore("等页面就绪")
class ChatHomeScrollBenchmark {

    @get:Rule
    val benchmarkRule = MacrobenchmarkRule()

    @Test
    fun scrollChatHome() {
        benchmarkRule.measureRepeated(
            packageName = PACKAGE_NAME,
            metrics = listOf(FrameTimingMetric()),
            startupMode = StartupMode.WARM,
            iterations = 5,
        ) {
            pressHome()
            startActivityAndWait()
            // 骨架：从上往下滑一屏，页面就绪后换成目标列表的稳定滑动。
            device.swipe(540, 1600, 540, 400, 20)
        }
    }

    private companion object {
        const val PACKAGE_NAME = "top.qiuli55.flux.mobile"
    }
}
