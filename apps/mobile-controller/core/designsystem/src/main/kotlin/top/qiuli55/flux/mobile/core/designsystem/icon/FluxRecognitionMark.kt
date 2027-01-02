package top.qiuli55.flux.mobile.core.designsystem.icon

import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.Dp
import top.qiuli55.flux.mobile.core.designsystem.R
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** Flux 标识。调用方提供可读名称时，图形只负责装饰。 */
@Composable
fun FluxRecognitionMark(
    size: Dp,
    modifier: Modifier = Modifier,
    color: Color = FluxTheme.colors.accent,
) {
    Icon(
        painter = painterResource(R.drawable.flux_brand_mark),
        contentDescription = null,
        modifier = modifier.size(size),
        tint = color,
    )
}
