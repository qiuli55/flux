package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.height
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.isSpecified
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/**
 * affectUI NumberTicker 的 Compose 版：每一位数字像里程表一样滚到新值。
 *
 * 只做 transform / opacity：旧数字向上退出、新数字从下方进入；减少动态时直接跳到目标值。
 * 读屏只播报完整数值（contentDescription），逐位滚动的文本不会重复朗读。
 */
@Composable
fun AuiNumberTicker(
    value: Long,
    modifier: Modifier = Modifier,
    format: (Long) -> String = { it.toString() },
    durationMs: Int = 900,
    textStyle: TextStyle = FluxTheme.type.caption,
    color: Color = FluxTheme.colors.ink,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val enterEasing = FluxTheme.motion.easeEnter
    val text = format(value)
    var from by remember { mutableStateOf(text) }
    var to by remember { mutableStateOf(text) }
    var lastValue by remember { mutableStateOf(value) }
    var downward by remember { mutableStateOf(false) }
    val progress = remember { Animatable(1f) }

    LaunchedEffect(value, text, reduceMotion) {
        if (text == to) return@LaunchedEffect
        downward = value < lastValue
        lastValue = value
        from = to
        to = text
        if (reduceMotion) {
            progress.snapTo(1f)
            return@LaunchedEffect
        }
        progress.snapTo(0f)
        progress.animateTo(1f, tween(durationMs, easing = enterEasing))
    }

    val cells = remember(from, to) { auiTickerCells(from, to) }
    val glyphStyle = remember(textStyle) {
        val size = textStyle.fontSize.takeIf { it.isSpecified } ?: 14.sp
        textStyle.copy(
            lineHeight = textStyle.lineHeight.takeIf { it.isSpecified } ?: (size * 1.25f),
            fontFeatureSettings = "tnum",
        )
    }
    val roll = if (reduceMotion) 1f else progress.value
    val lineHeight = remember(glyphStyle) { glyphStyle.lineHeight }
    val rowHeight = with(LocalDensity.current) { lineHeight.toDp() }

    Row(modifier.semantics(mergeDescendants = true) { contentDescription = text }) {
        cells.forEach { cell ->
            when (cell) {
                is AuiTickerCell.Roll -> TickerRoll(
                    from = cell.from,
                    to = cell.to,
                    progress = roll,
                    downward = downward,
                    rowHeight = rowHeight,
                    style = glyphStyle,
                    color = color,
                )
                is AuiTickerCell.Still -> Text(
                    text = cell.char.toString(),
                    style = glyphStyle,
                    color = color,
                    maxLines = 1,
                )
            }
        }
    }
}

@Composable
private fun TickerRoll(
    from: Char,
    to: Char,
    progress: Float,
    downward: Boolean,
    rowHeight: androidx.compose.ui.unit.Dp,
    style: TextStyle,
    color: Color,
) {
    val heightPx = with(LocalDensity.current) { rowHeight.toPx() }
    Box(Modifier.height(rowHeight).clipToBounds()) {
        val direction = if (downward) 1f else -1f
        if (from != ' ') {
            Text(
                text = from.toString(),
                style = style,
                color = color,
                maxLines = 1,
                modifier = Modifier.graphicsLayer { translationY = direction * progress * heightPx },
            )
        }
        Text(
            text = to.toString(),
            style = style,
            color = color,
            maxLines = 1,
            modifier = Modifier.graphicsLayer { translationY = -direction * (1f - progress) * heightPx },
        )
    }
}

/** 一位数字的滚动来源与目标；新出现的位从空白滚入。 */
internal sealed interface AuiTickerCell {
    data class Roll(val from: Char, val to: Char) : AuiTickerCell
    data class Still(val char: Char) : AuiTickerCell
}

/**
 * 从右往左对齐新旧数字，保证个位在数字增长时保持身份（99 → 100 只有百位是新滚入的）。
 */
internal fun auiTickerCells(previous: String, current: String): List<AuiTickerCell> {
    val cells = ArrayDeque<AuiTickerCell>()
    var previousIndex = previous.length - 1
    var currentIndex = current.length - 1
    while (currentIndex >= 0) {
        val target = current[currentIndex]
        val source = if (previousIndex >= 0) previous[previousIndex] else null
        val cell = if (target.isDigit() && (source == null || source.isDigit())) {
            AuiTickerCell.Roll(source ?: ' ', target)
        } else {
            AuiTickerCell.Still(target)
        }
        cells.addFirst(cell)
        previousIndex--
        currentIndex--
    }
    return cells.toList()
}
