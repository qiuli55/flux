package top.qiuli55.flux.mobile.ui.research

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.ManageSearch
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.key
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

@Composable
fun rememberResearchRunPlayer(
    spec: ResearchRunSpec = ResearchRunSpec.Demo,
): ResearchRunPlayer {
    val scope = rememberCoroutineScope()
    return remember(scope, spec) { ResearchRunPlayer(scope = scope, spec = spec) }
}

/**
 * Research run 页面：mock 时间线进入即播放，Stop / Restart 直接驱动播放器。
 *
 * 接入真实并行任务后，把 [rememberResearchRunPlayer] 换成事件源即可，
 * [ResearchRunCard] 仍然只消费 [ResearchRunState]。
 */
@Composable
fun ResearchRunScreen(
    extraTop: Dp = 0.dp,
    showBack: Boolean = true,
    onBack: () -> Unit = {},
    spec: ResearchRunSpec = ResearchRunSpec.Demo,
) {
    val player = rememberResearchRunPlayer(spec)
    LaunchedEffect(player) { player.play() }
    DisposableEffect(player) {
        onDispose { player.cancel() }
    }

    Column(
        Modifier
            .fillMaxSize()
            .padding(top = extraTop),
    ) {
        Row(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (showBack) {
                ResearchBackButton(onBack)
            }
            Spacer(Modifier.weight(1f))
            ResearchDemoChip()
        }
        Column(
            Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 28.dp),
        ) {
            key(player.runId) {
                ResearchRunCard(
                    state = player.state,
                    onToggleTask = player::toggleTask,
                    onStopRestart = {
                        if (player.state.phase == ResearchRunPhase.RUNNING) {
                            player.stop()
                        } else {
                            player.play()
                        }
                    },
                )
            }
        }
    }
}

@Composable
fun ResearchRunEntry(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = FluxTheme.colors
    Row(
        modifier
            .clip(FluxTheme.shapes.pill)
            .background(colors.surface)
            .border(1.dp, colors.line, FluxTheme.shapes.pill)
            .clickable(onClick = onClick)
            .padding(start = 10.dp, end = 14.dp, top = 8.dp, bottom = 8.dp)
            .testTag(ResearchRunTestTags.ENTRY),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier
                .size(24.dp)
                .clip(FluxTheme.shapes.r7)
                .background(colors.accentBg),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                Icons.Outlined.ManageSearch,
                contentDescription = null,
                tint = colors.accent,
                modifier = Modifier.size(15.dp),
            )
        }
        Spacer(Modifier.size(8.dp))
        Text(
            text = "Research run",
            style = FluxTheme.type.labelXs.copy(fontSize = 12.sp, lineHeight = 16.sp),
            color = colors.ink,
            maxLines = 1,
        )
        Spacer(Modifier.size(6.dp))
        Text(
            text = "演示",
            style = FluxTheme.type.micro.copy(fontSize = 9.5.sp, lineHeight = 14.sp),
            color = colors.muted,
            maxLines = 1,
        )
    }
}

@Composable
private fun ResearchBackButton(onBack: () -> Unit) {
    val colors = FluxTheme.colors
    Row(
        Modifier
            .size(34.dp)
            .clip(CircleShape)
            .background(colors.surface)
            .border(1.dp, colors.line, CircleShape)
            .clickable(onClick = onBack)
            .testTag(ResearchRunTestTags.BACK),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Outlined.ArrowBack,
            contentDescription = "返回",
            tint = colors.secondary,
            modifier = Modifier.size(18.dp),
        )
    }
}

@Composable
private fun ResearchDemoChip() {
    val colors = FluxTheme.colors
    Row(
        Modifier
            .clip(FluxTheme.shapes.pill)
            .background(colors.subtle)
            .padding(horizontal = 10.dp, vertical = 5.dp),
    ) {
        Text(
            text = "演示数据",
            style = FluxTheme.type.meta.copy(fontSize = 10.5.sp, lineHeight = 15.sp),
            color = colors.muted,
            maxLines = 1,
        )
    }
}
