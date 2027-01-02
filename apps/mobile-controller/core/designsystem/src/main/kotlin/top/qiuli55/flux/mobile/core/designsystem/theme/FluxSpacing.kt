package top.qiuli55.flux.mobile.core.designsystem.theme

import androidx.compose.runtime.Immutable
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * 间距令牌（设计令牌.json「空间」、01 第 1 节）。
 *
 * 基数 4 dp；组件内边距优先取这些值，页面左右固定用 [pageMargin]，
 * 所有可交互元素热区不小于 [minTouchTarget]。
 */
@Immutable
data class FluxSpacing(
    val s4: Dp = 4.dp,
    val s8: Dp = 8.dp,
    val s12: Dp = 12.dp,
    val s16: Dp = 16.dp,
    val s20: Dp = 20.dp,
    val s24: Dp = 24.dp,
    val s32: Dp = 32.dp,
    val s48: Dp = 48.dp,
    val pageMargin: Dp = 20.dp,
    val minTouchTarget: Dp = 48.dp,
)

val FluxSpacingDefault: FluxSpacing = FluxSpacing()
