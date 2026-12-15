package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/**
 * 文字扫光：高亮光带大约每 [durationMs] 从文字左侧扫到右侧，只改画刷偏移。
 *
 * [active] 为 false 或减少动态时退回静态文字，不保留无限动画；颜色一律来自调用方的主题令牌。
 */
@Composable
fun AuiShimmerText(
    text: String,
    modifier: Modifier = Modifier,
    active: Boolean = true,
    style: TextStyle = FluxTheme.type.caption,
    color: Color = FluxTheme.colors.ink,
    durationMs: Int = 2_000,
    maxLines: Int = 1,
    overflow: TextOverflow = TextOverflow.Ellipsis,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val animated = active && !reduceMotion
    var widthPx by remember { mutableFloatStateOf(0f) }
    val sweep = if (animated) {
        val transition = rememberInfiniteTransition(label = "aui-shimmer")
        val value by transition.animateFloat(
            initialValue = 0f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMs.coerceAtLeast(200), easing = LinearEasing),
                repeatMode = RepeatMode.Restart,
            ),
            label = "aui-shimmer-sweep",
        )
        value
    } else {
        0f
    }
    val density = LocalDensity.current
    val bandPx = with(density) { 30.dp.toPx() }
    val width = widthPx.coerceAtLeast(bandPx)
    val center = -bandPx + (width + bandPx * 2f) * sweep
    val base = color
    val highlight = if (color.alpha < .95f) {
        color.copy(alpha = 1f)
    } else {
        FluxTheme.colors.canvas
    }
    val paintStyle = if (animated) {
        style.copy(
            brush = Brush.linearGradient(
                colors = listOf(base, highlight, base),
                start = Offset(center - bandPx, 0f),
                end = Offset(center + bandPx, 0f),
            ),
        )
    } else {
        style
    }
    Text(
        text = text,
        modifier = modifier.onSizeChanged { widthPx = it.width.toFloat() },
        style = paintStyle,
        color = if (animated) Color.Unspecified else color,
        maxLines = maxLines,
        overflow = overflow,
    )
}
