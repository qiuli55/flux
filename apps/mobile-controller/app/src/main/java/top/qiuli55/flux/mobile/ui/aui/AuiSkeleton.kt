package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/**
 * affectUI Skeleton / Shimmer 的 Compose 版：灰色占位块上扫过一条弱光。
 *
 * 光带只是一次位移（transform），减少动态时保持静止；骨架本身不参与语义树。
 * 尺寸按内容真实大小传，加载完成的文字不会把行高顶开。
 */
@Composable
fun AuiSkeleton(
    modifier: Modifier = Modifier,
    height: Dp = 12.dp,
    shape: RoundedCornerShape = FluxTheme.shapes.r6,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val fill = FluxTheme.colors.subtle
    val sheen = FluxTheme.colors.surface.copy(alpha = .62f)
    BoxWithConstraints(
        modifier
            .fillMaxWidth()
            .height(height)
            .clip(shape)
            .background(fill)
            .semantics { contentDescription = "加载中" },
    ) {
        if (!reduceMotion) {
            val transition = rememberInfiniteTransition(label = "aui-skeleton")
            val sweep by transition.animateFloat(
                initialValue = 0f,
                targetValue = 1f,
                animationSpec = infiniteRepeatable(tween(1_600, easing = LinearEasing), RepeatMode.Restart),
                label = "aui-skeleton-sweep",
            )
            val band = maxWidth * .42f
            val bandPx = with(LocalDensity.current) { band.toPx() }
            val travelPx = with(LocalDensity.current) { (maxWidth + band).toPx() }
            Box(
                Modifier
                    .fillMaxHeight()
                    .width(band)
                    .graphicsLayer { translationX = travelPx * sweep - bandPx }
                    .background(
                        Brush.horizontalGradient(
                            colors = listOf(Color.Transparent, sheen, Color.Transparent),
                        ),
                    ),
            )
        }
    }
}

/**
 * 一组骨架的容器：角色是 status / busy，超过 [delayMs] 才开始淡入，
 * 加载很快时不会闪一下骨架。
 */
@Composable
fun AuiLoading(
    label: String = "加载中",
    modifier: Modifier = Modifier,
    delayMs: Int = FluxTheme.motion.skeletonDelay,
    content: @Composable () -> Unit,
) {
    var visible by remember { mutableStateOf(delayMs <= 0) }
    LaunchedEffect(delayMs) {
        if (delayMs > 0) {
            delay(delayMs.toLong())
            visible = true
        }
    }
    Column(
        modifier.semantics(mergeDescendants = true) { contentDescription = label },
    ) {
        AnimatedVisibility(
            visible = visible,
            enter = fadeIn(tween(if (FluxTheme.reduceMotion) 0 else 180)),
        ) {
            content()
        }
    }
}

