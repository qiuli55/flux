package top.qiuli55.flux.mobile.core.designsystem.theme

import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.Hyphens
import androidx.compose.ui.text.style.LineBreak
import androidx.compose.ui.text.style.LineHeightStyle
import org.junit.Assert.assertEquals
import org.junit.Test

/** FE-01：23 个文字样式令牌的字号 / 行高 / 字重与 01 第 2.2 节表格逐一一致。 */
class FluxTypographyTest {

    private data class Spec(val size: Int, val lineHeight: Int, val weight: FontWeight)

    private val specs = linkedMapOf(
        "serifDisplayL" to Spec(32, 44, FontWeight.Normal),
        "serifDisplay" to Spec(30, 42, FontWeight.Normal),
        "serifHeadlineL" to Spec(27, 38, FontWeight.Normal),
        "serifHeadline" to Spec(25, 35, FontWeight.Normal),
        "serifHeadlineS" to Spec(22, 30, FontWeight.Normal),
        "serifTitle" to Spec(19, 28, FontWeight.Normal),
        "serifEntry" to Spec(24, 32, FontWeight.Normal),
        "titleL" to Spec(20, 28, FontWeight.Bold),
        "titleM" to Spec(18, 26, FontWeight.Bold),
        "titleS" to Spec(16, 24, FontWeight.Bold),
        "label" to Spec(15, 22, FontWeight.Bold),
        "labelS" to Spec(14, 20, FontWeight.Bold),
        "labelXs" to Spec(13, 18, FontWeight.Bold),
        "bodyL" to Spec(16, 28, FontWeight.Normal),
        "body" to Spec(14, 24, FontWeight.Normal),
        "bodyRead" to Spec(14, 27, FontWeight.Normal),
        "bodyS" to Spec(13, 22, FontWeight.Normal),
        "caption" to Spec(12, 18, FontWeight.Normal),
        "captionStrong" to Spec(12, 18, FontWeight.Bold),
        "meta" to Spec(11, 16, FontWeight.Normal),
        "metaStrong" to Spec(11, 16, FontWeight.Bold),
        "micro" to Spec(10, 14, FontWeight.Normal),
        "microStrong" to Spec(10, 14, FontWeight.Bold),
    )

    private fun textStyle(name: String): TextStyle = when (name) {
        "serifDisplayL" -> FluxTypographyDefault.serifDisplayL
        "serifDisplay" -> FluxTypographyDefault.serifDisplay
        "serifHeadlineL" -> FluxTypographyDefault.serifHeadlineL
        "serifHeadline" -> FluxTypographyDefault.serifHeadline
        "serifHeadlineS" -> FluxTypographyDefault.serifHeadlineS
        "serifTitle" -> FluxTypographyDefault.serifTitle
        "serifEntry" -> FluxTypographyDefault.serifEntry
        "titleL" -> FluxTypographyDefault.titleL
        "titleM" -> FluxTypographyDefault.titleM
        "titleS" -> FluxTypographyDefault.titleS
        "label" -> FluxTypographyDefault.label
        "labelS" -> FluxTypographyDefault.labelS
        "labelXs" -> FluxTypographyDefault.labelXs
        "bodyL" -> FluxTypographyDefault.bodyL
        "body" -> FluxTypographyDefault.body
        "bodyRead" -> FluxTypographyDefault.bodyRead
        "bodyS" -> FluxTypographyDefault.bodyS
        "caption" -> FluxTypographyDefault.caption
        "captionStrong" -> FluxTypographyDefault.captionStrong
        "meta" -> FluxTypographyDefault.meta
        "metaStrong" -> FluxTypographyDefault.metaStrong
        "micro" -> FluxTypographyDefault.micro
        "microStrong" -> FluxTypographyDefault.microStrong
        else -> error("未知样式 $name")
    }

    @Test
    fun `共 23 个样式令牌`() {
        assertEquals(23, specs.size)
    }

    @Test
    fun `字号行高与字重和规格一致`() {
        for ((name, spec) in specs) {
            val style = textStyle(name)
            assertEquals("$name 字号", spec.size.toFloat(), style.fontSize.value, 0.01f)
            assertEquals("$name 行高", spec.lineHeight.toFloat(), style.lineHeight.value, 0.01f)
            assertEquals("$name 字重", spec.weight, style.fontWeight)
            assertEquals("$name 字距", 0f, style.letterSpacing.value, 0.01f)
        }
    }

    @Test
    fun `中文换行与行高裁剪符合约定`() {
        for ((name, _) in specs) {
            val style = textStyle(name)
            assertEquals("$name LineBreak", LineBreak.Paragraph, style.lineBreak)
            assertEquals("$name Hyphens", Hyphens.None, style.hyphens)
            assertEquals(
                "$name 行高对齐",
                LineHeightStyle.Alignment.Center,
                style.lineHeightStyle?.alignment,
            )
            assertEquals(
                "$name 行高裁剪",
                LineHeightStyle.Trim.None,
                style.lineHeightStyle?.trim,
            )
        }
    }
}
