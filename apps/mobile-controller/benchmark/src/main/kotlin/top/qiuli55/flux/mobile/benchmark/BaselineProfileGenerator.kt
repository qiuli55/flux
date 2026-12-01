package top.qiuli55.flux.mobile.benchmark

import androidx.benchmark.macro.junit4.BaselineProfileRule
import org.junit.Ignore
import org.junit.Rule
import org.junit.Test

/**
 * FE-20：Baseline Profile 生成器骨架。
 *
 * 页面就绪后去掉 @Ignore，在 arm64 真机/模拟器上运行：
 *   ./gradlew :benchmark:generateBaselineProfile
 * 产物写到 app/src/main/baseline-prof.txt 或 app/src/release/generated/baselineProfiles/。
 */
@Ignore("等页面就绪")
class BaselineProfileGenerator {

    @get:Rule
    val baselineProfileRule = BaselineProfileRule()

    @Test
    fun generate() {
        baselineProfileRule.collect(packageName = PACKAGE_NAME) {
            pressHome()
            startActivityAndWait()
            // 等主要页面就绪后补：进入对话、滚动消息、打开画布等关键路径。
        }
    }

    private companion object {
        const val PACKAGE_NAME = "top.qiuli55.flux.mobile"
    }
}
