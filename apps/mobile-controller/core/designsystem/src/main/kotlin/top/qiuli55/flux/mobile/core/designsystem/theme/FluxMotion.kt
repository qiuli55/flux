package top.qiuli55.flux.mobile.core.designsystem.theme

import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.animation.core.Easing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.runtime.Immutable

/**
 * 动效令牌（设计令牌.json「动效」、02 第 1.1–1.3 节）。
 *
 * 组件里不允许写裸时长或裸曲线；减少动态效果时统一取 [FluxTheme.reduceMotion]，
 * 页面过渡与展开动画直接切换。
 */
@Immutable
data class FluxMotion(
    /** 颜色、透明度、图标切换、选中态、按下叠加层淡出。 */
    val state: Int = 120,
    /** 浮层、下拉菜单、确认面板、对话框、Toast 进入。 */
    val popoverIn: Int = 180,
    /** 上述元素退出。 */
    val popoverOut: Int = 120,
    /** 页面前进进入。 */
    val pageIn: Int = 220,
    /** 页面后退退出。 */
    val pageOut: Int = 180,
    /** 卡片展开与收起、内容高度变化。 */
    val expand: Int = 220,
    /** 程序触发的平滑滚动。 */
    val scroll: Int = 220,
    /** 环形进度转一圈。 */
    val spin: Int = 1000,
    /** 流式光标亮。 */
    val caretOn: Int = 530,
    /** 流式光标灭。 */
    val caretOff: Int = 530,
    /** 加载超过此时长才显示骨架屏。 */
    val skeletonDelay: Int = 300,
    /** 连接中断超过此时长才显示「正在重新连接…」。 */
    val reconnectDelay: Int = 2000,
    /** 原位变化：展开、收起、颜色、位置调整。 */
    val easeStandard: Easing = CubicBezierEasing(0.2f, 0f, 0f, 1f),
    /** 元素进入屏幕。 */
    val easeEnter: Easing = CubicBezierEasing(0.05f, 0.7f, 0.1f, 1f),
    /** 元素离开屏幕。 */
    val easeExit: Easing = CubicBezierEasing(0.3f, 0f, 0.8f, 0.15f),
    /** 进度旋转、进度条。 */
    val easeLinear: Easing = LinearEasing,
)

val FluxMotionDefault: FluxMotion = FluxMotion()
