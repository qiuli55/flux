package top.qiuli55.flux.mobile.benchmark

import androidx.benchmark.macro.junit4.MacrobenchmarkRule
import org.junit.Ignore
import org.junit.Rule
import org.junit.Test

/**
 * FE-00 骨架：只保证 :benchmark 模块与被测 :app 能一起编译。
 * 真正的启动/滚动基准与 Baseline Profile 由 FE-20 补全。
 */
@Ignore("FE-00 骨架占位，FE-20 补全基准用例")
class StartupBenchmark {

    @get:Rule
    val benchmarkRule = MacrobenchmarkRule()

    @Test
    fun startup() {
        // FE-20 实现：measureRepeated { startActivityAndWait() } 等。
    }
}
