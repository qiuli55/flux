package top.qiuli55.flux.mobile.core.designsystem.theme

import kotlinx.coroutines.flow.StateFlow

/** 主题模式（docs/ENGINEERING.md 5.6.3）。 */
enum class ThemeMode {
    SYSTEM,
    LIGHT,
    DARK,
}

/**
 * 主题模式的读取与切换接口（FE-01 只定接口）。
 *
 * 持久化实现（偏好键 `theme.mode`，存 `flux_app`）归 FE-04；界面切换通过该接口
 * 更新状态即可，**不重建 Activity**。实现方须保证 [setMode] 之后 [mode] 立即发出新值。
 */
interface ThemeController {
    val mode: StateFlow<ThemeMode>

    fun setMode(mode: ThemeMode)
}
