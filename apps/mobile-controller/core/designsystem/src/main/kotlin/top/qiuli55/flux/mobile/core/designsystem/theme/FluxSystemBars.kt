package top.qiuli55.flux.mobile.core.designsystem.theme

import android.app.Activity
import android.os.Build
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat

/**
 * 状态栏 / 导航栏图标明暗（01 第 1 节）。
 *
 * 浅色主题用深色图标，深色主题用浅色图标；两个栏使用同一规则。
 */
data class FluxSystemBarIcons(
    val lightStatusBarIcons: Boolean,
    val lightNavigationBarIcons: Boolean,
)

/** 纯函数工具：给定主题深浅，返回两个系统栏应使用的图标明暗。 */
fun fluxSystemBarIcons(isDark: Boolean): FluxSystemBarIcons = FluxSystemBarIcons(
    lightStatusBarIcons = !isDark,
    lightNavigationBarIcons = !isDark,
)

/**
 * 把当前主题应用到宿主 Window 的状态栏与导航栏图标。
 *
 * 只改图标明暗与对比度强制，不填背景色；背景由页面自身的 edge-to-edge 底色决定。
 */
@Composable
fun FluxSystemBarsEffect(isDark: Boolean = FluxTheme.colors.isDark) {
    val view = LocalView.current
    if (view.isInEditMode) return
    val window = (view.context as? Activity)?.window ?: return
    val icons = fluxSystemBarIcons(isDark)
    SideEffect {
        val controller = WindowCompat.getInsetsController(window, view)
        controller.isAppearanceLightStatusBars = icons.lightStatusBarIcons
        controller.isAppearanceLightNavigationBars = icons.lightNavigationBarIcons
        // 三键导航时由页面自行填色，关闭系统对比度强制（API 29 起可用）。
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            window.isNavigationBarContrastEnforced = false
        }
    }
}
