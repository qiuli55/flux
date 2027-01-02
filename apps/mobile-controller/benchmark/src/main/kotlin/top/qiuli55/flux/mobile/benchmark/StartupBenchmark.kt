package top.qiuli55.flux.mobile.benchmark

import androidx.benchmark.macro.FrameTimingMetric
import androidx.benchmark.macro.StartupMode
import androidx.benchmark.macro.StartupTimingMetric
import androidx.benchmark.macro.junit4.MacrobenchmarkRule
import org.junit.Ignore
import org.junit.Rule
import org.junit.Test

/**
 * FE-20：冷启动基准骨架。
 *
 * 页面与启动链路就绪后去掉 @Ignore，并在 CI 性能作业（continue-on-error）里跟踪趋势。
 * 阈值只记录、不阻断发布（docs/ENGINEERING.md 5.10）。
 */
@Ignore("等页面就绪")
class StartupBenchmark {

    @get:Rule
    val benchmarkRule = MacrobenchmarkRule()

    @Test
    fun coldStartup() {
        benchmarkRule.measureRepeated(
            packageName = PACKAGE_NAME,
            metrics = listOf(StartupTimingMetric(), FrameTimingMetric()),
            startupMode = StartupMode.COLD,
            iterations = 5,
        ) {
            pressHome()
            startActivityAndWait()
        }
    }

    private companion object {
        const val PACKAGE_NAME = "top.qiuli55.flux.mobile"
    }
}
