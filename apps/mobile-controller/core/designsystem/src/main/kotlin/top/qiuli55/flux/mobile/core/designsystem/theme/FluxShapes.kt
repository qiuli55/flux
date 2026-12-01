package top.qiuli55.flux.mobile.core.designsystem.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Immutable
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * 圆角令牌（01 第 4.1 节）。
 *
 * 页面最常用的是 [r7] / [r12] / [r14] / [r18] / [r20]；其余尺寸来自同一张表，
 * 供具体组件引用，组件内不要直接写 `RoundedCornerShape(13.dp)` 之类的裸值。
 */
@Immutable
data class FluxShapes(
    val r4: RoundedCornerShape = RoundedCornerShape(4.dp),
    val r5: RoundedCornerShape = RoundedCornerShape(5.dp),
    val r6: RoundedCornerShape = RoundedCornerShape(6.dp),
    val r7: RoundedCornerShape = RoundedCornerShape(7.dp),
    val r8: RoundedCornerShape = RoundedCornerShape(8.dp),
    val r9: RoundedCornerShape = RoundedCornerShape(9.dp),
    val r10: RoundedCornerShape = RoundedCornerShape(10.dp),
    val r11: RoundedCornerShape = RoundedCornerShape(11.dp),
    val r12: RoundedCornerShape = RoundedCornerShape(12.dp),
    val r13: RoundedCornerShape = RoundedCornerShape(13.dp),
    val r14: RoundedCornerShape = RoundedCornerShape(14.dp),
    val r16: RoundedCornerShape = RoundedCornerShape(16.dp),
    val r17: RoundedCornerShape = RoundedCornerShape(17.dp),
    val r18: RoundedCornerShape = RoundedCornerShape(18.dp),
    val r20: RoundedCornerShape = RoundedCornerShape(20.dp),
    val r21: RoundedCornerShape = RoundedCornerShape(21.dp),
    val pill: RoundedCornerShape = RoundedCornerShape(percent = 50),
)

/** 描边宽度（01 第 4.2 节）：1 dp 默认、1.5 dp 选中、2 dp 输入框状态与焦点环。 */
@Immutable
data class FluxStrokes(
    val hairline: Dp = 1.dp,
    val selected: Dp = 1.5.dp,
    val focus: Dp = 2.dp,
)

val FluxShapesDefault: FluxShapes = FluxShapes()

val FluxStrokesDefault: FluxStrokes = FluxStrokes()
