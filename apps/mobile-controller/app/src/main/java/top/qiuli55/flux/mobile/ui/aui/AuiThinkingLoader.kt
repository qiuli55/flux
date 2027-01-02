package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

enum class AuiThinkingSize { SM, MD }

enum class AuiThinkingVariant { PLAIN, PILL }

/**
 * affectUI ThinkingLoader 的 Compose 版：一圈细射线 + 一行会换词的弱色标签。
 *
 * 阶段可以在定时器里自己走，也可以由流式事件用 [phaseIndex] 控制；[done] 后射线收成对勾，
 * 标签换成「思考了 N 秒」。标签切换只做位移/透明度，减少动态时直接换字。
 */
@Composable
fun AuiThinkingLoader(
    phases: List<String>,
    modifier: Modifier = Modifier,
    phaseIndex: Int? = null,
    intervalMs: Int = 2_200,
    done: Boolean = false,
    startedAtMs: Long = 0L,
    doneLabel: (Int) -> String = { "思考了 ${auiTook(it)}" },
    size: AuiThinkingSize = AuiThinkingSize.MD,
    variant: AuiThinkingVariant = AuiThinkingVariant.PLAIN,
    textStyle: TextStyle = FluxTheme.type.caption,
    color: Color = FluxTheme.colors.secondary,
    labelModifier: Modifier = Modifier,
    labelContent: (@Composable (String) -> Unit)? = null,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val safePhases = remember(phases) {
        phases.map { it.trim() }.filter { it.isNotEmpty() }.ifEmpty { listOf("正在思考…") }
    }
    var step by remember(safePhases) { mutableIntStateOf(0) }
    LaunchedEffect(done, phaseIndex, safePhases.size, intervalMs) {
        if (done || phaseIndex != null || safePhases.size < 2) return@LaunchedEffect
        val wait = intervalMs.coerceAtLeast(200)
        while (true) {
            delay(wait.toLong())
            if (step < safePhases.lastIndex) step += 1
        }
    }

    val index = (phaseIndex ?: step).coerceIn(0, safePhases.lastIndex)
    val startedAt = remember(startedAtMs) {
        startedAtMs.takeIf { it > 0L } ?: System.currentTimeMillis()
    }
    var seconds by remember { mutableIntStateOf(1) }
    LaunchedEffect(done, startedAt) {
        val elapsed = {
            ((System.currentTimeMillis() - startedAt) / 1_000L).toInt().coerceAtLeast(1)
        }
        seconds = elapsed()
        if (!done) {
            while (true) {
                delay(1_000L)
                seconds = elapsed()
            }
        }
    }

    val label = if (done) doneLabel(seconds) else safePhases[index]
    val iconSize: Dp = if (size == AuiThinkingSize.SM) 14.dp else 16.dp
    val pill = variant == AuiThinkingVariant.PILL
    val shape = RoundedCornerShape(999.dp)
    Row(
        modifier = modifier
            .then(
                if (pill) {
                    Modifier
                        .clip(shape)
                        .background(FluxTheme.colors.surface)
                        .border(1.dp, FluxTheme.colors.line, shape)
                        .padding(horizontal = 9.dp, vertical = 4.dp)
                } else {
                    Modifier
                },
            )
            .heightIn(min = if (size == AuiThinkingSize.SM) 20.dp else 24.dp)
            .semantics { liveRegion = LiveRegionMode.Polite },
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        Box(Modifier.size(iconSize), contentAlignment = Alignment.Center) {
            if (done) {
                Icon(
                    Icons.Outlined.Check,
                    contentDescription = null,
                    tint = FluxTheme.colors.accent,
                    modifier = Modifier.size(iconSize),
                )
            } else {
                AuiRaySpinner(size = iconSize, color = FluxTheme.colors.accent, reduceMotion = reduceMotion)
            }
        }
        Box(labelModifier) {
            if (labelContent != null) {
                labelContent(label)
            } else if (reduceMotion) {
                ThinkingLabel(label, textStyle, color)
            } else {
                Crossfade(
                    targetState = label,
                    animationSpec = tween(220, easing = FluxTheme.motion.easeStandard),
                    label = "aui-thinking-label",
                ) { text ->
                    ThinkingLabel(text, textStyle, color)
                }
            }
        }
    }
}

@Composable
private fun ThinkingLabel(
    text: String,
    textStyle: TextStyle,
    color: Color,
) {
    Text(
        text = text,
        style = textStyle,
        color = color,
        maxLines = 1,
        overflow = TextOverflow.Ellipsis,
    )
}

/** 八根射线依次变亮；减少动态时是一圈静止的弱色射线。 */
@Composable
private fun AuiRaySpinner(size: Dp, color: Color, reduceMotion: Boolean) {
    val transition = rememberInfiniteTransition(label = "aui-thinking-spinner")
    val phase by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(900, easing = LinearEasing), RepeatMode.Restart),
        label = "aui-thinking-phase",
    )
    Canvas(Modifier.size(size)) {
        val stroke = 1.5.dp.toPx()
        val center = Offset(this.size.width / 2f, this.size.height / 2f)
        val outer = this.size.minDimension * 0.46f
        val inner = this.size.minDimension * 0.2f
        repeat(8) { index ->
            val alpha = if (reduceMotion) {
                0.5f
            } else {
                val t = (phase - index / 8f + 1f) % 1f
                0.18f + 0.82f * (1f - t) * (1f - t)
            }
            rotate(index * 45f, pivot = center) {
                drawLine(
                    color = color.copy(alpha = alpha),
                    start = Offset(center.x, center.y - outer),
                    end = Offset(center.x, center.y - inner),
                    strokeWidth = stroke,
                    cap = StrokeCap.Round,
                )
            }
        }
    }
}
