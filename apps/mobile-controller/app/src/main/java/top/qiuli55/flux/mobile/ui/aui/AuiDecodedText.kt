package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.style.TextOverflow
import kotlin.random.Random
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

internal const val AUI_DECODE_DURATION_MS = 350

/**
 * affectUI 逐字解码的 Compose 版：乱码从左往右逐步收敛到目标文本。
 *
 * 只用于行标签（工具名/摘要、思考首句、命令行标题）；正文 token 流不进这里，避免影响阅读。
 * 减少动态时直接显示目标文本。默认按 [text] 变化重新解码，流式标签可传稳定的 [decodeKey] 只解码一次。
 */
@Composable
fun AuiDecodedText(
    text: String,
    modifier: Modifier = Modifier,
    style: TextStyle = FluxTheme.type.caption,
    color: Color = FluxTheme.colors.ink,
    durationMs: Int = AUI_DECODE_DURATION_MS,
    startDelayMs: Int = 0,
    decodeKey: Any? = text,
    decode: Boolean = true,
    maxLines: Int = 1,
    overflow: TextOverflow = TextOverflow.Ellipsis,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val hasText = text.isNotEmpty()
    val random = remember(decodeKey) { Random.Default }
    val progress = remember(decodeKey, reduceMotion, hasText) {
        Animatable(if (reduceMotion || !decode || !hasText || durationMs <= 0) 1f else 0f)
    }
    LaunchedEffect(decodeKey, reduceMotion, decode, hasText, durationMs) {
        if (reduceMotion || !decode || !hasText || durationMs <= 0) {
            progress.snapTo(1f)
            return@LaunchedEffect
        }
        progress.snapTo(0f)
        if (startDelayMs > 0) delay(startDelayMs.toLong())
        progress.animateTo(1f, tween(durationMs, easing = LinearEasing))
    }
    val value = if (reduceMotion || !decode) 1f else progress.value
    val display = if (value >= 1f) text else auiDecodeText(text, value, random)
    Text(
        text = display,
        modifier = modifier,
        style = style,
        color = color,
        maxLines = maxLines,
        overflow = overflow,
    )
}

/**
 * 解码进度 [progress] 下：前 [progress] 比例保留原文，其余字符替换成同类乱码。
 * 空格保持原样，避免解码过程中折行位置跳动。
 */
internal fun auiDecodeText(
    text: String,
    progress: Float,
    random: Random = Random.Default,
): String {
    val clamped = progress.coerceIn(0f, 1f)
    if (clamped >= 1f) return text
    val fixed = (clamped * text.length).toInt()
    return buildString(text.length) {
        text.forEachIndexed { index, char ->
            append(if (index < fixed) char else auiScrambleChar(char, random))
        }
    }
}

private const val SCRAMBLE_LOWER = "abcdefghijklmnopqrstuvwxyz"
private const val SCRAMBLE_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
private const val SCRAMBLE_ALL = SCRAMBLE_LOWER + SCRAMBLE_UPPER
private const val SCRAMBLE_CJK =
    "的一是在不了有和人这中大为上个国我以要他时来用们生到作地于出就分对成会可主发年动同工也能下过子说产种面而方后多定行学法所民得经十三之进着等部度家电力里如水化高自二理起小物现实加量都两体制机当使点从业本去把性好应开它合还因由其些然前外天政四日那社义事平形相全表间样与关各重新线内数正心反你明看原又么利比或但质气第向道命此变条只没结解问意建月公无系军很情者最立代想已通并提直题党程展五果料象员革位入常文总次品式活设及管特件长求老头基资边流路级少图山统接知较将组见计别她手角期根论运农指几九区强放决西被干做必战先回则任取据处队南给色光门即保治北造百规热领七海口东导器压志世金增争济阶油思术极交受联什认六共权收证改清己美再采转更单风切打白教速花带安场身车例真务具万每目至达走积示议声报斗完类八离华名确才科张信马节话米整空元况今集温传土许步群广石记需段研界拉林律叫且究观越织装影算低持音众书布复容儿须际商非验连断深难近矿千周委素技备半办青省列习响约支般史感劳便团往酸历市克何除消构府称太准精值号率族维划选标写存候毛亲快效斯院查江型眼王按格养易置派层片始却专状育厂京识适属圆包火住调满县局照参红细引听该铁价严"

internal fun auiScrambleChar(char: Char, random: Random): Char = when {
    char.isWhitespace() -> char
    char.isDigit() -> '0' + random.nextInt(10)
    char in 'a'..'z' -> SCRAMBLE_LOWER[random.nextInt(SCRAMBLE_LOWER.length)]
    char in 'A'..'Z' -> SCRAMBLE_UPPER[random.nextInt(SCRAMBLE_UPPER.length)]
    char.code >= 0x2E80 -> SCRAMBLE_CJK[random.nextInt(SCRAMBLE_CJK.length)]
    else -> SCRAMBLE_ALL[random.nextInt(SCRAMBLE_ALL.length)]
}
