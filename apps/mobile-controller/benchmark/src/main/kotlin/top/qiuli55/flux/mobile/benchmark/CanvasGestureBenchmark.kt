package top.qiuli55.flux.mobile.benchmark

import androidx.benchmark.macro.FrameTimingMetric
import androidx.benchmark.macro.StartupMode
import androidx.benchmark.macro.junit4.MacrobenchmarkRule
import org.junit.Ignore
import org.junit.Rule
import org.junit.Test

/**
 * FE-20：画布手势基准骨架。
 *
 * 等 FE-12 画布就绪后，测量拖拽/缩放等手势期间的主线程与渲染耗时。
 */
@Ignore("等页面就绪")
class CanvasGestureBenchmark {

    @get:Rule
    val benchmarkRule = MacrobenchmarkRule()

    @Test
    fun canvasPanAndZoom() {
        benchmarkRule.measureRepeated(
            packageName = PACKAGE_NAME,
            metrics = listOf(FrameTimingMetric()),
            startupMode = StartupMode.WARM,
            iterations = 5,
        ) {
            pressHome()
            startActivityAndWait()
            // 骨架：拖拽一次再双指缩放一次。页面就绪后替换为画布坐标。
            device.swipe(400, 1000, 800, 1000, 20)
            device.swipe(500, 1200, 700, 1000, 10)
            device.swipe(700, 1000, 500, 1200, 10)
        }
    }

    private companion object {
        const val PACKAGE_NAME = "top.qiuli55.flux.mobile"
    }
}
