package top.qiuli55.flux.mobile.core.designsystem.component.chip

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxDisabledSemantics
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxFocusRing
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxPressedOverlay
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

enum class FluxChipTone { Neutral, Accent, Success, Warn, Error }

@Composable
private fun FluxChipTone.container(): Color = when (this) {
    FluxChipTone.Neutral -> FluxTheme.colors.subtle
    FluxChipTone.Accent -> FluxTheme.colors.accentBg
    FluxChipTone.Success -> FluxTheme.colors.successBg
    FluxChipTone.Warn -> FluxTheme.colors.warnBg
    FluxChipTone.Error -> FluxTheme.colors.errorBg
}

@Composable
private fun FluxChipTone.content(): Color = when (this) {
    FluxChipTone.Neutral -> FluxTheme.colors.secondary
    FluxChipTone.Accent -> FluxTheme.colors.accent
    FluxChipTone.Success -> FluxTheme.colors.success
    FluxChipTone.Warn -> FluxTheme.colors.warn
    FluxChipTone.Error -> FluxTheme.colors.error
}

/** 6.2.1 状态芯片：高 25、圆角 7、不可点击。 */
@Composable
fun FluxStatusChip(
    text: String,
    modifier: Modifier = Modifier,
    tone: FluxChipTone = FluxChipTone.Neutral,
) {
    Box(
        modifier = modifier
            .heightIn(min = 25.dp)
            .background(tone.container(), FluxTheme.shapes.r7)
            .padding(horizontal = 10.dp, vertical = 4.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            style = FluxTheme.type.metaStrong,
            color = tone.content(),
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

/** 6.2.2 设备筛选芯片：状态芯片 + down 12，热区高 48。 */
@Composable
fun FluxDeviceFilterChip(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    selected: Boolean = false,
    enabled: Boolean = true,
) {
    val interaction = remember { MutableInteractionSource() }
    val tone = if (selected) FluxChipTone.Accent else FluxChipTone.Neutral
    Box(
        modifier = modifier
            .heightIn(min = 48.dp)
            .clickable(
                interactionSource = interaction,
                indication = null,
                enabled = enabled,
                role = Role.Button,
                onClick = onClick,
            )
            .fluxFocusRing(interaction, FluxTheme.shapes.r7, cornerRadiusDp = 7)
            .fluxDisabledSemantics(enabled, reason = "不可用")
            .semantics {
                contentDescription = "设备筛选，当前：$text"
                stateDescription = if (selected) "已选中" else "未选中"
            }
            .padding(vertical = 11.dp),
        contentAlignment = Alignment.Center,
    ) {
        Row(
            modifier = Modifier
                .height(25.dp)
                .background(tone.container(), FluxTheme.shapes.r7)
                .fluxPressedOverlay(interaction, filled = false, shape = FluxTheme.shapes.r7)
                .padding(start = 10.dp, end = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = text,
                style = FluxTheme.type.metaStrong,
                color = tone.content(),
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Box(modifier = Modifier.size(width = 4.dp, height = 1.dp))
            Icon(
                imageVector = FluxIcons.down,
                contentDescription = null,
                modifier = Modifier.size(12.dp),
                tint = FluxTheme.colors.secondary,
            )
        }
    }
}

/** 6.2.3 创作类型分段筛选：高 35、圆角 9、高 48 热区，横向滚动。 */
@Composable
fun FluxSegmentedFilter(
    items: List<String>,
    selectedIndex: Int,
    onSelected: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier.horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(9.dp),
    ) {
        items.forEachIndexed { index, item ->
            val selected = index == selectedIndex
            val interaction = remember(item) { MutableInteractionSource() }
            Box(
                modifier = Modifier
                    .heightIn(min = 48.dp)
                    .clickable(
                        interactionSource = interaction,
                        indication = null,
                        role = Role.Tab,
                        onClick = { onSelected(index) },
                    )
                    .fluxFocusRing(interaction, FluxTheme.shapes.r9, cornerRadiusDp = 9)
                    .semantics {
                        role = Role.Tab
                        this.selected = selected
                    }
                    .padding(vertical = 6.5.dp),
                contentAlignment = Alignment.Center,
            ) {
                Box(
                    modifier = Modifier
                        .height(35.dp)
                        .background(
                            if (selected) FluxTheme.colors.accentBg else FluxTheme.colors.canvas,
                            FluxTheme.shapes.r9,
                        )
                        .fluxPressedOverlay(interaction, filled = false, shape = FluxTheme.shapes.r9)
                        .padding(horizontal = 16.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = item,
                        style = if (selected) FluxTheme.type.captionStrong else FluxTheme.type.caption,
                        color = if (selected) FluxTheme.colors.accent else FluxTheme.colors.secondary,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}

/** 6.2.4 执行设置芯片。 */
@Composable
fun FluxEngineChip(
    label: String,
    value: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    expanded: Boolean = false,
    loading: Boolean = false,
    error: Boolean = false,
    unconfigured: Boolean = false,
    enabled: Boolean = true,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val borderColor = when {
        error -> colors.error
        expanded -> colors.accent
        else -> colors.line
    }
    Box(
        modifier = modifier
            .widthIn(min = 76.dp)
            .heightIn(min = 48.dp)
            .clickable(
                interactionSource = interaction,
                indication = null,
                enabled = enabled,
                role = Role.Button,
                onClick = onClick,
            )
            .fluxFocusRing(interaction, shapes.r12, cornerRadiusDp = 12)
            .fluxDisabledSemantics(enabled, reason = "不可用")
            .padding(vertical = 1.dp),
    ) {
        Column(
            modifier = Modifier
                .heightIn(min = 46.dp)
                .background(colors.surface, shapes.r12)
                .border(if (expanded) 1.5.dp else 1.dp, borderColor, shapes.r12)
                .fluxPressedOverlay(interaction, filled = false, shape = shapes.r12)
                .padding(start = 11.dp, end = 10.dp, top = 7.dp, bottom = 6.dp),
        ) {
            Text(text = label, style = FluxTheme.type.microStrong, color = colors.secondary)
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (loading) {
                    Box(
                        modifier = Modifier
                            .size(width = 60.dp, height = 10.dp)
                            .background(colors.subtle, shapes.r5),
                    )
                } else {
                    Text(
                        text = if (unconfigured) "未配置" else value,
                        style = FluxTheme.type.labelXs,
                        color = when {
                            unconfigured -> colors.disabledInk
                            else -> colors.accent
                        },
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    if (error) {
                        Box(modifier = Modifier.size(width = 4.dp, height = 1.dp))
                        Icon(
                            imageVector = FluxIcons.alert,
                            contentDescription = null,
                            modifier = Modifier.size(14.dp),
                            tint = colors.error,
                        )
                    }
                }
                Box(modifier = Modifier.size(width = 6.dp, height = 1.dp))
                Icon(
                    imageVector = FluxIcons.down,
                    contentDescription = null,
                    modifier = Modifier
                        .size(14.dp)
                        .graphicsLayer { rotationZ = if (expanded) 180f else 0f },
                    tint = colors.accent,
                )
            }
        }
    }
}

/** 6.2.5 本次选择标签：高 25，可移除时附 close 12。 */
@Composable
fun FluxRequestTag(
    text: String,
    modifier: Modifier = Modifier,
    tone: FluxChipTone = FluxChipTone.Accent,
    onRemove: (() -> Unit)? = null,
) {
    val interaction = remember { MutableInteractionSource() }
    Row(
        modifier = modifier
            .heightIn(min = 25.dp)
            .background(tone.container(), FluxTheme.shapes.r7)
            .padding(
                start = 10.dp,
                end = if (onRemove == null) 10.dp else 4.dp,
                top = 4.dp,
                bottom = 4.dp,
            ),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = text,
            style = FluxTheme.type.metaStrong,
            color = tone.content(),
            maxLines = 1,
        )
        if (onRemove != null) {
            Box(modifier = Modifier.size(width = 4.dp, height = 1.dp))
            Box(
                modifier = Modifier
                    .size(48.dp)
                    .clickable(
                        interactionSource = interaction,
                        indication = null,
                        role = Role.Button,
                        onClick = onRemove,
                    )
                    .fluxFocusRing(interaction, FluxTheme.shapes.pill)
                    .semantics { contentDescription = "移除 $text" },
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = FluxIcons.close,
                    contentDescription = null,
                    modifier = Modifier.size(12.dp),
                    tint = tone.content(),
                )
            }
        }
    }
}

/** 6.2.6 Agent 分段按钮：高 34、圆角 8，不可用仍可点击。 */
@Composable
fun FluxAgentSegment(
    name: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    available: Boolean = true,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    Box(
        modifier = modifier
            .heightIn(min = 48.dp)
            .clickable(
                interactionSource = interaction,
                indication = null,
                role = Role.Tab,
                onClick = onClick,
            )
            .fluxFocusRing(interaction, shapes.r8, cornerRadiusDp = 8)
            .semantics {
                role = Role.Tab
                this.selected = selected
                if (!available) stateDescription = "当前不可用"
            }
            .padding(vertical = 7.dp),
        contentAlignment = Alignment.Center,
    ) {
        Box(
            modifier = Modifier
                .height(34.dp)
                .background(
                    when {
                        !available -> colors.disabled
                        selected -> colors.accentBg
                        else -> colors.surface
                    },
                    shapes.r8,
                )
                .then(
                    when {
                        !available -> Modifier
                        selected -> Modifier.border(1.5.dp, colors.accent, shapes.r8)
                        else -> Modifier.border(1.dp, colors.line, shapes.r8)
                    }
                )
                .fluxPressedOverlay(interaction, filled = false, shape = shapes.r8)
                .padding(horizontal = 10.dp),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                text = name,
                style = if (selected) FluxTheme.type.captionStrong else FluxTheme.type.caption,
                color = when {
                    !available -> colors.disabledInk
                    selected -> colors.accent
                    else -> colors.secondary
                },
                maxLines = 1,
            )
        }
    }
}

/** 6.2.7 思考档位：64 × 25、间距 9，热区高 48。 */
@Composable
fun FluxThinkingSegment(
    options: List<String>,
    selectedIndex: Int,
    onSelected: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(modifier = modifier, horizontalArrangement = Arrangement.spacedBy(9.dp)) {
        options.forEachIndexed { index, option ->
            val selected = index == selectedIndex
            val interaction = remember(option) { MutableInteractionSource() }
            Box(
                modifier = Modifier
                    .heightIn(min = 48.dp)
                    .clickable(
                        interactionSource = interaction,
                        indication = null,
                        role = Role.RadioButton,
                        onClick = { onSelected(index) },
                    )
                    .fluxFocusRing(interaction, FluxTheme.shapes.r7, cornerRadiusDp = 7)
                    .semantics {
                        role = Role.RadioButton
                        this.selected = selected
                    }
                    .padding(vertical = 11.5.dp),
                contentAlignment = Alignment.Center,
            ) {
                Box(
                    modifier = Modifier
                        .widthIn(min = 48.dp)
                        .height(25.dp)
                        .background(
                            if (selected) FluxTheme.colors.accentBg else FluxTheme.colors.subtle,
                            FluxTheme.shapes.r7,
                        )
                        .fluxPressedOverlay(interaction, filled = false, shape = FluxTheme.shapes.r7)
                        .padding(horizontal = 10.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = option,
                        style = FluxTheme.type.metaStrong,
                        color = if (selected) FluxTheme.colors.accent else FluxTheme.colors.secondary,
                        maxLines = 1,
                    )
                }
            }
        }
    }
}
