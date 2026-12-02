package top.qiuli55.flux.mobile.core.designsystem.component.common

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.interaction.InteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 调试展示页用来强制渲染按下 / 焦点外观；正式界面保持 [Default]。 */
enum class FluxInteractionPreview { Default, Pressed, Focused }

val LocalFluxInteractionPreview = staticCompositionLocalOf { FluxInteractionPreview.Default }

/**
 * 按下态叠加层（01 第 3.1、5 节）。
 *
 * 填充类组件用 12%，表面类组件用 8%；不缩放、不位移。叠加层颜色统一取
 * `color.ink`，出现立即、消失由调用方的 `motion.state` 淡出控制。
 */
@Composable
fun Modifier.fluxPressedOverlay(
    interactionSource: InteractionSource,
    filled: Boolean,
    shape: Shape,
): Modifier {
    val actuallyPressed by interactionSource.collectIsPressedAsState()
    val pressed = actuallyPressed || LocalFluxInteractionPreview.current == FluxInteractionPreview.Pressed
    if (!pressed) return this
    val alpha = if (filled) 0.12f else 0.08f
    return background(FluxTheme.colors.ink.copy(alpha = alpha), shape)
}

/**
 * 焦点环（01 第 5 节）：外侧 2 dp `color.accent`，圆角 = 组件圆角 + 2。
 * 只负责画环，焦点本身由调用方的 `focusable` / 可点击组件提供。
 */
@Composable
fun Modifier.fluxFocusRing(
    interactionSource: InteractionSource,
    shape: Shape,
    cornerRadiusDp: Int? = null,
): Modifier {
    val actuallyFocused by interactionSource.collectIsFocusedAsState()
    val focused = actuallyFocused || LocalFluxInteractionPreview.current == FluxInteractionPreview.Focused
    if (!focused) return this
    val ringShape = if (cornerRadiusDp != null) {
        RoundedCornerShape((cornerRadiusDp + 2).dp)
    } else {
        shape
    }
    return border(2.dp, FluxTheme.colors.accent, ringShape)
}

/**
 * 禁用语义：仍可被 TalkBack 聚焦，读出「不可用」与原因（01 第 5 节）。
 *
 * 视觉禁用态由各组件按令牌绘制；这里只补语义，避免只靠颜色表达。
 */
fun Modifier.fluxDisabledSemantics(enabled: Boolean, reason: String? = null): Modifier {
    if (enabled) return this
    return semantics {
        disabled()
        if (!reason.isNullOrBlank()) {
            stateDescription = reason
        }
    }
}
