package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

data class AuiProgressStep(
    val id: String,
    val label: String,
    val done: Boolean = false,
)

/**
 * affectUI ProgressTracker 的 Compose 版：标题 + 计数 + 细进度条 + 清单。
 *
 * 进度条用 scaleX（transform）增长，计数用 NumberTicker 滚动；颜色只有墨色和主色，
 * 没有额外交互时步骤行只读。
 */
@Composable
fun AuiProgressTracker(
    steps: List<AuiProgressStep>,
    modifier: Modifier = Modifier,
    title: String? = null,
    onToggle: ((String) -> Unit)? = null,
) {
    val done = steps.count { it.done }
    val total = steps.size
    val progress = if (total == 0) 0f else done.toFloat() / total
    val animated by animateFloatAsState(
        targetValue = progress,
        animationSpec = tween(if (FluxTheme.reduceMotion) 0 else 320, easing = FluxTheme.motion.easeStandard),
        label = "aui-progress",
    )
    val shape = FluxTheme.shapes.r10
    Column(
        modifier
            .fillMaxWidth()
            .clip(shape)
            .background(FluxTheme.colors.surface)
            .border(1.dp, FluxTheme.colors.line, shape)
            .padding(horizontal = 14.dp, vertical = 12.dp)
            .semantics(mergeDescendants = false) {
                contentDescription = "$done / $total 已完成"
            },
    ) {
        if (title != null) {
            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = title,
                    style = FluxTheme.type.labelS,
                    color = FluxTheme.colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    AuiNumberTicker(
                        value = done.toLong(),
                        format = { it.toString() },
                        durationMs = 260,
                        textStyle = FluxTheme.type.meta,
                        color = FluxTheme.colors.secondary,
                    )
                    Text(
                        text = " / $total",
                        style = auiMonoStyle(FluxTheme.type.meta, 11.sp),
                        color = FluxTheme.colors.muted,
                    )
                }
            }
            Spacer(Modifier.height(10.dp))
        }
        Box(
            Modifier
                .fillMaxWidth()
                .height(3.dp)
                .clip(FluxTheme.shapes.pill)
                .background(FluxTheme.colors.line),
        ) {
            Box(
                Modifier
                    .fillMaxWidth()
                    .height(3.dp)
                    .graphicsLayer {
                        scaleX = animated
                        transformOrigin = androidx.compose.ui.graphics.TransformOrigin(0f, .5f)
                    }
                    .background(FluxTheme.colors.accent),
            )
        }
        if (steps.isNotEmpty()) {
            Spacer(Modifier.height(8.dp))
            steps.forEach { step -> ProgressStepRow(step, onToggle) }
        }
    }
}

@Composable
private fun ProgressStepRow(step: AuiProgressStep, onToggle: ((String) -> Unit)?) {
    val done = step.done
    Row(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 40.dp)
            .then(
                if (onToggle == null) {
                    Modifier
                } else {
                    Modifier
                        .clip(FluxTheme.shapes.r7)
                        .clickable(role = Role.Checkbox) { onToggle(step.id) }
                },
            )
            .padding(horizontal = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(16.dp), contentAlignment = Alignment.Center) {
            if (done) {
                Box(
                    Modifier
                        .size(16.dp)
                        .background(FluxTheme.colors.accent, CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        Icons.Outlined.Check,
                        contentDescription = null,
                        tint = FluxTheme.colors.onAccent,
                        modifier = Modifier.size(11.dp),
                    )
                }
            } else {
                Box(
                    Modifier
                        .size(16.dp)
                        .border(1.dp, FluxTheme.colors.edge, CircleShape),
                )
            }
        }
        Spacer(Modifier.width(10.dp))
        Text(
            text = step.label,
            style = FluxTheme.type.bodyS,
            color = if (done) FluxTheme.colors.muted else FluxTheme.colors.secondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
    }
}
