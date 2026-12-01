package top.qiuli55.flux.mobile.benchmark

import androidx.benchmark.macro.FrameTimingMetric
import androidx.benchmark.macro.StartupMode
import androidx.benchmark.macro.junit4.MacrobenchmarkRule
import org.junit.Ignore
import org.junit.Rule
import org.junit.Test

/**
 * FE-20：流式输出基准骨架。
 *
 * 等 FE-07/FE-08 的 SSE 流式渲染就绪后，用固定的回放数据测量持续追加时的掉帧。
 */
@Ignore("等页面就绪")
class StreamingOutputBenchmark {

    @get:Rule
    val benchmarkRule = MacrobenchmarkRule()

    @Test
    fun streamMessageOutput() {
        benchmarkRule.measureRepeated(
            packageName = PACKAGE_NAME,
            metrics = listOf(FrameTimingMetric()),
            startupMode = StartupMode.WARM,
            iterations = 5,
        ) {
            pressHome()
            startActivityAndWait()
            // 骨架：流式追加期间跟随滚动。页面就绪后改为等待固定回放结束。
            repeat(5) {
                device.swipe(540, 1700, 540, 500, 10)
            }
        }
    }

    private companion object {
        const val PACKAGE_NAME = "top.qiuli55.flux.mobile"
    }
}
