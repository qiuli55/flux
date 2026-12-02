package top.qiuli55.flux.mobile.core.designsystem.theme

import android.content.Context
import android.provider.Settings
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.token.DarkFluxColors
import top.qiuli55.flux.mobile.core.designsystem.token.FluxColors
import top.qiuli55.flux.mobile.core.designsystem.token.LightFluxColors

/** 当前主题的 [FluxColors]；业务代码只从这里取色。 */
val LocalFluxColors = staticCompositionLocalOf<FluxColors> { LightFluxColors }

/** 当前主题的 23 个文字样式。 */
val LocalFluxTypography = staticCompositionLocalOf { FluxTypographyDefault }

/** 当前主题的圆角令牌。 */
val LocalFluxShapes = staticCompositionLocalOf { FluxShapesDefault }

/** 当前主题的描边宽度。 */
val LocalFluxStrokes = staticCompositionLocalOf { FluxStrokesDefault }

/** 当前主题的间距令牌。 */
val LocalFluxSpacing = staticCompositionLocalOf { FluxSpacingDefault }

/** 当前主题的动效令牌。 */
val LocalFluxMotion = staticCompositionLocalOf { FluxMotionDefault }

/** 系统是否要求减少动态效果（02 第 1.3 节）。 */
val LocalReduceMotion = staticCompositionLocalOf { false }

/**
 * 读取系统「移除动画 / 过渡动画缩放」设置。
 *
 * 满足任一为 0 即进入减少动态效果模式；进入页面时读取一次即可，系统设置改变
 * 会在下一次进入 composition 时生效。
 */
@Composable
fun rememberReduceMotion(): Boolean {
    val context = LocalContext.current
    return remember(context) { isReduceMotionEnabled(context) }
}

internal fun isReduceMotionEnabled(context: Context): Boolean {
    val resolver = context.contentResolver
    val animator = Settings.Global.getFloat(
        resolver,
        Settings.Global.ANIMATOR_DURATION_SCALE,
        1f,
    )
    val transition = Settings.Global.getFloat(
        resolver,
        Settings.Global.TRANSITION_ANIMATION_SCALE,
        1f,
    )
    return animator == 0f || transition == 0f
}

/**
 * 纸间主题入口。
 *
 * 通过 [CompositionLocalProvider] 提供颜色、排版、圆角、描边、间距、动效与
 * 减少动态效果标记；切换 [ThemeMode] 只触发重组，**不重建 Activity**。
 * Material3 的 [MaterialTheme] 仅做兼容映射，业务代码不得读取
 * `MaterialTheme.colorScheme`。
 */
@Composable
fun FluxTheme(
    mode: ThemeMode = ThemeMode.SYSTEM,
    content: @Composable () -> Unit,
) {
    val dark = when (mode) {
        ThemeMode.SYSTEM -> isSystemInDarkTheme()
        ThemeMode.LIGHT -> false
        ThemeMode.DARK -> true
    }
    val colors = if (dark) DarkFluxColors else LightFluxColors
    val reduceMotion = rememberReduceMotion()

    CompositionLocalProvider(
        LocalFluxColors provides colors,
        LocalFluxTypography provides FluxTypographyDefault,
        LocalFluxShapes provides FluxShapesDefault,
        LocalFluxStrokes provides FluxStrokesDefault,
        LocalFluxSpacing provides FluxSpacingDefault,
        LocalFluxMotion provides FluxMotionDefault,
        LocalReduceMotion provides reduceMotion,
    ) {
        MaterialTheme(
            colorScheme = colors.toMaterialColorScheme(),
            typography = FluxTypographyDefault.toMaterialTypography(),
            shapes = FluxShapesDefault.toMaterialShapes(),
        ) {
            content()
        }
    }
}

/** 主题令牌入口；用法与 MaterialTheme 相同。 */
object FluxTheme {
    val colors: FluxColors
        @Composable @ReadOnlyComposable get() = LocalFluxColors.current

    val type: FluxTypography
        @Composable @ReadOnlyComposable get() = LocalFluxTypography.current

    val shapes: FluxShapes
        @Composable @ReadOnlyComposable get() = LocalFluxShapes.current

    val strokes: FluxStrokes
        @Composable @ReadOnlyComposable get() = LocalFluxStrokes.current

    val spacing: FluxSpacing
        @Composable @ReadOnlyComposable get() = LocalFluxSpacing.current

    val motion: FluxMotion
        @Composable @ReadOnlyComposable get() = LocalFluxMotion.current

    /** 当前是否应跳过非必要动画。 */
    val reduceMotion: Boolean
        @Composable @ReadOnlyComposable get() = LocalReduceMotion.current

    /** 减少动态效果时返回 0，否则返回令牌时长。 */
    @Composable
    fun duration(millis: Int): Int = if (reduceMotion) 0 else millis
}

/**
 * 兼容映射：Material3 组件（第三方或系统组件）会读取这套 colorScheme；
 * 纸间业务组件仍然只读取 [FluxTheme.colors]。
 */
private fun FluxColors.toMaterialColorScheme(): ColorScheme = if (isDark) {
    darkColorScheme(
        primary = accent,
        onPrimary = onAccent,
        primaryContainer = accentBg,
        onPrimaryContainer = accent,
        secondary = secondary,
        onSecondary = surface,
        secondaryContainer = subtle,
        onSecondaryContainer = ink,
        background = canvas,
        onBackground = ink,
        surface = surface,
        onSurface = ink,
        surfaceVariant = subtle,
        onSurfaceVariant = secondary,
        outline = edge,
        outlineVariant = line,
        error = error,
        onError = onAccent,
        errorContainer = errorBg,
        onErrorContainer = error,
        scrim = scrim,
    )
} else {
    lightColorScheme(
        primary = accent,
        onPrimary = onAccent,
        primaryContainer = accentBg,
        onPrimaryContainer = accent,
        secondary = secondary,
        onSecondary = surface,
        secondaryContainer = subtle,
        onSecondaryContainer = ink,
        background = canvas,
        onBackground = ink,
        surface = surface,
        onSurface = ink,
        surfaceVariant = subtle,
        onSurfaceVariant = secondary,
        outline = edge,
        outlineVariant = line,
        error = error,
        onError = onAccent,
        errorContainer = errorBg,
        onErrorContainer = error,
        scrim = scrim,
    )
}

private fun FluxTypography.toMaterialTypography(): Typography = Typography(
    titleLarge = titleL,
    titleMedium = titleM,
    titleSmall = titleS,
    bodyLarge = body,
    bodyMedium = body,
    bodySmall = bodyS,
    labelLarge = labelS,
    labelMedium = label,
    labelSmall = meta,
)

private fun FluxShapes.toMaterialShapes(): Shapes = Shapes(
    extraSmall = RoundedCornerShape(4.dp),
    small = r7,
    medium = r14,
    large = r20,
    extraLarge = r21,
)
