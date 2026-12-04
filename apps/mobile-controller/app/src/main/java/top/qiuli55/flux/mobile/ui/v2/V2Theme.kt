package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxSystemBarsEffect
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.LocalReduceMotion as PaperReduceMotion
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode
import top.qiuli55.flux.mobile.core.designsystem.token.DarkFluxColors
import top.qiuli55.flux.mobile.core.designsystem.token.LightFluxColors

/** Paper palette for screens still using the existing V2 presentation components. */
object V2Colors {
    private var dark by mutableStateOf(false)
    private val palette get() = if (dark) DarkFluxColors else LightFluxColors

    val isDark get() = dark
    internal fun applyDark(value: Boolean) {
        dark = value
    }

    val bg get() = palette.canvas
    val shellTop get() = palette.canvas
    val shellBottom get() = palette.canvas
    val white = Color.White
    val surface get() = palette.surface
    fun surface(alpha: Float): Color = palette.surface.copy(alpha = alpha)
    val ink get() = palette.ink
    fun ink(alpha: Float): Color = palette.ink.copy(alpha = alpha)
    val line get() = palette.line
    val lineSoft get() = palette.line
    val accent get() = palette.accent
    val accentBg get() = palette.accentBg
    val cyan500 get() = palette.accent
    val cyan700 get() = palette.secondary
    val cyan800 get() = palette.ink
    val cyan400 get() = palette.accent
    val avatarBlue get() = palette.accent
    val avatarInk get() = palette.onAccent
    val actionInk get() = palette.onAccent
    val amber get() = palette.warn
    val amber500 get() = palette.warn
    val amber700 get() = palette.warn
    val rose get() = palette.error
    val rose500 get() = palette.error
    val rose700 get() = palette.error
    val emerald get() = palette.success
    val emerald700 get() = palette.success
    val blue get() = palette.success
    val blue700 get() = palette.success
    val ringTrack get() = palette.line
    val indigo get() = palette.muted
    val violet get() = palette.secondary
    val scrim get() = palette.scrim
}

val V2SheetShape = RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp)

@Composable
fun FluxV2Theme(
    mode: ThemeMode = ThemeMode.SYSTEM,
    reduceMotion: Boolean = false,
    content: @Composable () -> Unit,
) {
    FluxTheme(mode = mode) {
        val dark = FluxTheme.colors.isDark
        if (V2Colors.isDark != dark) V2Colors.applyDark(dark)
        FluxSystemBarsEffect()
        CompositionLocalProvider(PaperReduceMotion provides (FluxTheme.reduceMotion || reduceMotion)) {
            content()
        }
    }
}
