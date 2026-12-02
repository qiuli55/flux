package top.qiuli55.flux.mobile.core.designsystem.icon

import androidx.compose.foundation.Canvas
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Matrix
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/**
 * 识别记号（01 第 4.4 节）：32 × 32 视口、`color.accent`、无填充。
 *
 * 左上 / 右下两段折角 3 dp，两行文字线 2.5 dp；按 [size] 等比缩放。
 * 使用尺寸：一级页 22、助理入口卡 28、消息说话人 20、登录 35、未登录卡 31。
 */
@Composable
fun FluxRecognitionMark(
    size: Dp,
    modifier: Modifier = Modifier,
    color: Color = FluxTheme.colors.accent,
) {
    Canvas(modifier = modifier) {
        val scale = this.size.minDimension / 32f
        fun path(d: String): Path = PathParser().parsePathString(d).toPath().also {
            it.transform(Matrix().apply { scale(scale, scale) })
        }

        drawPath(
            path = path("M5 23 V7 Q5 4 8 4 H23"),
            color = color,
            style = Stroke(width = 3f * scale, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
        drawPath(
            path = path("M27 9 V25 Q27 28 24 28 H9"),
            color = color,
            style = Stroke(width = 3f * scale, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
        drawPath(
            path = path("M11 13 L21 13"),
            color = color,
            style = Stroke(width = 2.5f * scale, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
        drawPath(
            path = path("M11 19 L17 19"),
            color = color,
            style = Stroke(width = 2.5f * scale, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}
