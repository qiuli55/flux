package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.TextUnit
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 工具名、参数和输出统一用等宽字体。 */
internal val AuiMono: FontFamily = FontFamily.Monospace

/** 等宽 + 等宽数字（tabular），计时器换数字时宽度不跳。 */
@Composable
internal fun auiMonoStyle(base: TextStyle, size: TextUnit? = null): TextStyle = base.copy(
    fontFamily = AuiMono,
    fontFeatureSettings = "tnum",
    fontSize = size ?: base.fontSize,
)

@Composable
internal fun auiInk(alpha: Float): Color = FluxTheme.colors.ink.copy(alpha = alpha)

/**
 * affectUI ToolCallCard 的计时口径：
 * 运行中始终给到十分之一秒；结束后不足 1 秒用毫秒，避免出现「0.0 秒」。
 */
internal fun auiFormatDuration(elapsedMs: Long, live: Boolean): String {
    val value = elapsedMs.coerceAtLeast(0L)
    if (!live && value < 1_000L) return "${value.coerceAtLeast(1)}ms"
    if (value < 60_000L) {
        val tenths = value / 100L
        return "${tenths / 10}.${tenths % 10}秒"
    }
    val seconds = value / 1_000L
    if (seconds < 3_600L) {
        return "${seconds / 60}分${(seconds % 60).toString().padStart(2, '0')}秒"
    }
    val hours = seconds / 3_600L
    if (hours < 24L) {
        return "${hours}小时${((seconds / 60) % 60).toString().padStart(2, '0')}分"
    }
    return "${hours / 24}天${hours % 24}小时"
}

/** ThinkingLoader 完成后「思考了多久」的口径。 */
internal fun auiTook(seconds: Int): String {
    val value = seconds.coerceAtLeast(0)
    if (value < 60) return "${value}秒"
    val minutes = value / 60
    if (minutes < 60) return "${minutes}分${value % 60}秒"
    val hours = minutes / 60
    if (hours < 24) return "${hours}小时${(minutes % 60).toString().padStart(2, '0')}分"
    return "${hours / 24}天${hours % 24}小时"
}

/**
 * 一次工具调用的秒表：运行中每 100ms 推一次，结束后冻结在最终值。
 *
 * 卡片刻在第一次出现时就是 DONE（历史回放）时返回 null——没有真实起点就不编造用时。
 */
@Composable
internal fun rememberAuiStopwatch(running: Boolean, startedAtMs: Long? = null): Long? {
    var startedAt by remember { mutableStateOf(startedAtMs?.takeIf { it > 0L }) }
    var elapsed by remember { mutableStateOf<Long?>(null) }
    LaunchedEffect(running, startedAtMs) {
        if (running) {
            val start = startedAtMs?.takeIf { it > 0L }
                ?: startedAt
                ?: System.currentTimeMillis().also { startedAt = it }
            while (true) {
                elapsed = (System.currentTimeMillis() - start).coerceAtLeast(0L)
                delay(100L)
            }
        } else {
            val start = startedAt ?: return@LaunchedEffect
            elapsed = (System.currentTimeMillis() - start).coerceAtLeast(0L)
            startedAt = null
        }
    }
    return elapsed
}
