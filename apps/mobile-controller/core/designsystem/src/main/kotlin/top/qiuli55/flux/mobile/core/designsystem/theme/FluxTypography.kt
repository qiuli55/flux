package top.qiuli55.flux.mobile.core.designsystem.theme

import androidx.compose.runtime.Immutable
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.PlatformTextStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.Hyphens
import androidx.compose.ui.text.style.LineBreak
import androidx.compose.ui.text.style.LineHeightStyle
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.R

/**
 * 字体族（docs/ENGINEERING.md 5.6.4）。
 *
 * * [sans] 系统中文无衬线（大多数设备为 Noto Sans CJK SC），不打包。
 * * [serif] 打包的 Noto Serif SC 子集，只含 GB2312 一级常用字、规格固定文案与
 *   ASCII；子集外的字回退系统衬线字体。见 `tools/subset_serif.py`。
 */
object FluxFonts {
    val sans: FontFamily = FontFamily.Default

    /**
     * 打包的 Noto Serif SC 子集（400 / 700 两档）。
     *
     * 只含 GB2312 一级常用字、规格固定文案与 ASCII；子集外的字由系统衬线回退。
     * 生成方式见 `tools/subset_serif.py`，许可证见 assets/licenses。
     */
    val serif: FontFamily = FontFamily(
        Font(R.font.noto_serif_sc_regular, FontWeight.Normal),
        Font(R.font.noto_serif_sc_bold, FontWeight.Bold),
    )
}

/**
 * 01 第 2.2 节的 23 个文字样式令牌。
 *
 * 全部关闭 `includeFontPadding`，行高 `Center / None`，字距 0；中文换行使用
 * `LineBreak.Paragraph` + `Hyphens.None`（01 第 2.2 节规则 3）。
 */
@Immutable
data class FluxTypography(
    val serifDisplayL: TextStyle,
    val serifDisplay: TextStyle,
    val serifHeadlineL: TextStyle,
    val serifHeadline: TextStyle,
    val serifHeadlineS: TextStyle,
    val serifTitle: TextStyle,
    val serifEntry: TextStyle,
    val titleL: TextStyle,
    val titleM: TextStyle,
    val titleS: TextStyle,
    val label: TextStyle,
    val labelS: TextStyle,
    val labelXs: TextStyle,
    val bodyL: TextStyle,
    val body: TextStyle,
    val bodyRead: TextStyle,
    val bodyS: TextStyle,
    val caption: TextStyle,
    val captionStrong: TextStyle,
    val meta: TextStyle,
    val metaStrong: TextStyle,
    val micro: TextStyle,
    val microStrong: TextStyle,
)

@OptIn(ExperimentalTextApi::class)
private fun fluxStyle(
    family: FontFamily,
    sizeSp: Int,
    lineHeightSp: Int,
    weight: FontWeight,
): TextStyle = TextStyle(
    fontFamily = family,
    fontSize = sizeSp.sp,
    lineHeight = lineHeightSp.sp,
    fontWeight = weight,
    letterSpacing = 0.sp,
    lineHeightStyle = LineHeightStyle(
        alignment = LineHeightStyle.Alignment.Center,
        trim = LineHeightStyle.Trim.None,
    ),
    lineBreak = LineBreak.Paragraph,
    hyphens = Hyphens.None,
    platformStyle = PlatformTextStyle(includeFontPadding = false),
)

/** 字体缩放时仍按规格行高比例排布；不接受系统以外的字距调整。 */
@OptIn(ExperimentalTextApi::class)
val FluxTypographyDefault: FluxTypography = FluxTypography(
    serifDisplayL = fluxStyle(FluxFonts.serif, 32, 44, FontWeight.Normal),
    serifDisplay = fluxStyle(FluxFonts.serif, 30, 42, FontWeight.Normal),
    serifHeadlineL = fluxStyle(FluxFonts.serif, 27, 38, FontWeight.Normal),
    serifHeadline = fluxStyle(FluxFonts.serif, 25, 35, FontWeight.Normal),
    serifHeadlineS = fluxStyle(FluxFonts.serif, 22, 30, FontWeight.Normal),
    serifTitle = fluxStyle(FluxFonts.serif, 19, 28, FontWeight.Normal),
    serifEntry = fluxStyle(FluxFonts.serif, 24, 32, FontWeight.Normal),
    titleL = fluxStyle(FluxFonts.sans, 20, 28, FontWeight.Bold),
    titleM = fluxStyle(FluxFonts.sans, 18, 26, FontWeight.Bold),
    titleS = fluxStyle(FluxFonts.sans, 16, 24, FontWeight.Bold),
    label = fluxStyle(FluxFonts.sans, 15, 22, FontWeight.Bold),
    labelS = fluxStyle(FluxFonts.sans, 14, 20, FontWeight.Bold),
    labelXs = fluxStyle(FluxFonts.sans, 13, 18, FontWeight.Bold),
    bodyL = fluxStyle(FluxFonts.sans, 16, 28, FontWeight.Normal),
    body = fluxStyle(FluxFonts.sans, 14, 24, FontWeight.Normal),
    bodyRead = fluxStyle(FluxFonts.sans, 14, 27, FontWeight.Normal),
    bodyS = fluxStyle(FluxFonts.sans, 13, 22, FontWeight.Normal),
    caption = fluxStyle(FluxFonts.sans, 12, 18, FontWeight.Normal),
    captionStrong = fluxStyle(FluxFonts.sans, 12, 18, FontWeight.Bold),
    meta = fluxStyle(FluxFonts.sans, 11, 16, FontWeight.Normal),
    metaStrong = fluxStyle(FluxFonts.sans, 11, 16, FontWeight.Bold),
    micro = fluxStyle(FluxFonts.sans, 10, 14, FontWeight.Normal),
    microStrong = fluxStyle(FluxFonts.sans, 10, 14, FontWeight.Bold),
)
