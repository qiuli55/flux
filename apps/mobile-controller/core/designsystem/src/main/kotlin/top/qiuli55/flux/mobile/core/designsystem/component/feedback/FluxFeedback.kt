package top.qiuli55.flux.mobile.core.designsystem.component.feedback

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.R
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 骨架块：`color.subtle`，圆角 5（01 第 6.10.4 节）。 */
@Composable
fun FluxSkeletonBlock(
    widthFraction: Float,
    modifier: Modifier = Modifier,
    height: Dp = 10.dp,
) {
    Spacer(
        modifier = modifier
            .fillMaxWidth(widthFraction)
            .height(height)
            .background(FluxTheme.colors.subtle, FluxTheme.shapes.r5),
    )
}

/** 流式回复未收到文字时的三行骨架：72% / 88% / 56%，行距 14。 */
@Composable
fun FluxSkeletonMessageLines(modifier: Modifier = Modifier) {
    Column(modifier = modifier.fillMaxWidth()) {
        FluxSkeletonBlock(widthFraction = 0.72f)
        Spacer(modifier = Modifier.height(14.dp))
        FluxSkeletonBlock(widthFraction = 0.88f)
        Spacer(modifier = Modifier.height(14.dp))
        FluxSkeletonBlock(widthFraction = 0.56f)
    }
}

/**
 * 电脑离线提示：消息进入排队，开机后自动处理。
 *
 * 文案固定为 [R.string.ds_computer_offline_queued]，各页面不要自造提示语
 * （ENGINEERING 5.9 OFFLINE-GATE）。使用 `liveRegion = Polite`，状态变化时播报一次。
 */
@Composable
fun ComputerOfflineNotice(
    modifier: Modifier = Modifier,
    text: String = stringResource(R.string.ds_computer_offline_queued),
) {
    val colors = FluxTheme.colors
    Row(
        modifier = modifier
            .fillMaxWidth()
            .background(colors.accentBg, FluxTheme.shapes.r14)
            .padding(horizontal = 13.dp, vertical = 12.dp)
            .semantics(mergeDescendants = true) {
                contentDescription = text
                liveRegion = LiveRegionMode.Polite
            },
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = FluxIcons.info,
            contentDescription = null,
            modifier = Modifier.size(18.dp),
            tint = colors.accent,
        )
        Spacer(modifier = Modifier.width(9.dp))
        Text(
            text = text,
            style = FluxTheme.type.labelXs,
            color = colors.accent,
        )
    }
}
