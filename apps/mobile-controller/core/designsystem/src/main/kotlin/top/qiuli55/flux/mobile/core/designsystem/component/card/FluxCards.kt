package top.qiuli55.flux.mobile.core.designsystem.component.card

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxChipTone
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxStatusChip
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxDisabledSemantics
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxFocusRing
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxPressedOverlay
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxRecognitionMark
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

@Composable
private fun Modifier.fluxCardClick(
    onClick: (() -> Unit)?,
    shape: Shape,
    cornerRadiusDp: Int,
): Modifier {
    if (onClick == null) return this
    val interaction = remember { MutableInteractionSource() }
    return this
        .clickable(
            interactionSource = interaction,
            indication = null,
            role = Role.Button,
            onClick = onClick,
        )
        .fluxPressedOverlay(interaction, filled = false, shape = shape)
        .fluxFocusRing(interaction, shape, cornerRadiusDp = cornerRadiusDp)
}

// ---------------------------------------------------------------- 6.3.1 内容卡

enum class FluxContentCardSize { Small, Large }

@Composable
fun FluxContentCard(
    modifier: Modifier = Modifier,
    size: FluxContentCardSize = FluxContentCardSize.Small,
    onClick: (() -> Unit)? = null,
    content: @Composable ColumnScope.() -> Unit,
) {
    val shapes = FluxTheme.shapes
    val shape = if (size == FluxContentCardSize.Small) shapes.r16 else shapes.r18
    val radius = if (size == FluxContentCardSize.Small) 16 else 18
    Column(
        modifier = modifier
            .fillMaxWidth()
            .background(FluxTheme.colors.surface, shape)
            .border(1.dp, FluxTheme.colors.line, shape)
            .fluxCardClick(onClick, shape, radius)
            .padding(16.dp),
        content = content,
    )
}

// ------------------------------------------------------- 6.3.2 助理入口卡

@Composable
fun FluxAssistantEntryCard(
    title: String,
    subtitle: String,
    description: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    statusLine: String? = null,
    compact: Boolean = false,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    Box(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = if (compact) 80.dp else 132.dp)
            .background(colors.surface, shapes.r20)
            .border(1.dp, colors.line, shapes.r20)
            .fluxCardClick(onClick, shapes.r20, 20)
            .semantics(mergeDescendants = true) {
                role = Role.Button
                contentDescription = buildString {
                    append(title).append("。").append(subtitle).append("。").append(description)
                    if (!statusLine.isNullOrBlank()) append("。").append(statusLine)
                }
            },
    ) {
        Box(
            modifier = Modifier
                .padding(top = if (compact) 13.dp else 21.dp)
                .width(3.dp)
                .height(42.dp)
                .background(colors.accent, FluxTheme.shapes.pill),
        )
        Column(
            modifier = Modifier.padding(
                start = 16.dp, top = if (compact) 12.dp else 21.dp,
                end = 48.dp, bottom = if (compact) 12.dp else 16.dp,
            ),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                FluxRecognitionMark(size = 28.dp)
                Spacer(modifier = Modifier.width(16.dp))
                Text(text = title, style = if (compact) FluxTheme.type.label else FluxTheme.type.serifEntry, color = colors.ink)
            }
            Spacer(modifier = Modifier.height(if (compact) 4.dp else 10.dp))
            Text(text = subtitle, style = FluxTheme.type.bodyS, color = colors.ink)
            if (!compact || !statusLine.isNullOrBlank()) {
                Spacer(modifier = Modifier.height(6.dp))
                Text(
                    text = statusLine ?: description,
                    style = FluxTheme.type.meta,
                    color = colors.secondary,
                )
            }
        }
        Icon(
            imageVector = FluxIcons.next,
            contentDescription = null,
            modifier = Modifier
                .align(Alignment.TopEnd)
                .padding(top = if (compact) 15.dp else 29.dp, end = 15.dp)
                .size(22.dp),
            tint = colors.accent,
        )
    }
}

// ------------------------------------------------------- 6.3.3 最近单聊行

enum class FluxRecentChatState(val label: String, val tone: FluxChipTone) {
    None("", FluxChipTone.Neutral),
    Running("进行中", FluxChipTone.Accent),
    AwaitingDecision("待确认", FluxChipTone.Warn),
    Failed("失败", FluxChipTone.Error),
}

@Composable
fun FluxRecentChatRow(
    agentInitial: String,
    title: String,
    subtitle: String,
    time: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    state: FluxRecentChatState = FluxRecentChatState.None,
) {
    val colors = FluxTheme.colors
    val interaction = remember { MutableInteractionSource() }
    Box(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 93.dp)
                .clickable(
                    interactionSource = interaction,
                    indication = null,
                    role = Role.Button,
                    onClick = onClick,
                )
                .fluxPressedOverlay(interaction, filled = false, shape = FluxTheme.shapes.r7)
                .fluxFocusRing(interaction, FluxTheme.shapes.r7, cornerRadiusDp = 7)
                .semantics(mergeDescendants = true) {
                    role = Role.Button
                    contentDescription = "$title，$subtitle，$time"
                    if (state != FluxRecentChatState.None) {
                        stateDescription = state.label
                    }
                }
                .padding(start = 22.dp, end = 23.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Box(
                modifier = Modifier
                    .size(39.dp)
                    .background(colors.surface, FluxTheme.shapes.r12)
                    .border(1.dp, colors.line, FluxTheme.shapes.r12),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = agentInitial,
                    style = FluxTheme.type.serifTitle.copy(fontSize = 18.sp),
                    color = colors.secondary,
                )
            }
            Spacer(modifier = Modifier.width(14.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    style = FluxTheme.type.label,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(modifier = Modifier.height(4.dp))
                Text(
                    text = subtitle,
                    style = FluxTheme.type.meta,
                    color = colors.secondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            Column(horizontalAlignment = Alignment.End) {
                Text(text = time, style = FluxTheme.type.micro, color = colors.secondary)
                if (state != FluxRecentChatState.None) {
                    Spacer(modifier = Modifier.height(5.dp))
                    FluxStatusChip(text = state.label, tone = state.tone)
                }
            }
        }
        Box(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .padding(start = 75.dp, end = 20.dp)
                .fillMaxWidth()
                .height(1.dp)
                .background(colors.line),
        )
    }
}

// ------------------------------------------------------- 6.3.4 创作卡

enum class FluxAssetType { Doc, Design, Page }

private fun FluxAssetType.icon(): ImageVector = when (this) {
    FluxAssetType.Doc -> FluxIcons.doc
    FluxAssetType.Design -> FluxIcons.design
    FluxAssetType.Page -> FluxIcons.page
}

private fun FluxAssetType.label(): String = when (this) {
    FluxAssetType.Doc -> "文档"
    FluxAssetType.Design -> "画布"
    FluxAssetType.Page -> "页面"
}

@Composable
fun FluxAssetCard(
    type: FluxAssetType,
    title: String,
    subtitle: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    thumbnail: (@Composable () -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 88.dp)
            .background(colors.surface, shapes.r16)
            .border(1.dp, colors.line, shapes.r16)
            .fluxCardClick(onClick, shapes.r16, 16)
            .semantics(mergeDescendants = true) {
                role = Role.Button
                contentDescription = "${type.label()}，$title，$subtitle"
            }
            .padding(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(width = 48.dp, height = 60.dp)
                .background(colors.accentBg, shapes.r7),
            contentAlignment = Alignment.Center,
        ) {
            if (thumbnail != null) {
                thumbnail()
            } else {
                Icon(
                    imageVector = type.icon(),
                    contentDescription = null,
                    modifier = Modifier.size(25.dp),
                    tint = colors.accent,
                )
            }
        }
        Spacer(modifier = Modifier.width(13.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(text = type.label(), style = FluxTheme.type.microStrong, color = colors.secondary)
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = title,
                style = FluxTheme.type.label,
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(modifier = Modifier.height(4.dp))
            Text(
                text = subtitle,
                style = FluxTheme.type.meta,
                color = colors.secondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Icon(
            imageVector = FluxIcons.next,
            contentDescription = null,
            modifier = Modifier.size(18.dp),
            tint = colors.accent,
        )
    }
}

// ------------------------------------------------ 6.3.5 作品卡（文档 / 缩略）

@Composable
fun FluxWorkCardDoc(
    typeLabel: String,
    title: String,
    summary: String,
    meta: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    Box(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 205.dp)
            .background(colors.surface, shapes.r18)
            .border(1.dp, colors.line, shapes.r18)
            .fluxCardClick(onClick, shapes.r18, 18)
            .semantics(mergeDescendants = true) {
                role = Role.Button
                contentDescription = "$typeLabel，$title，$summary，$meta"
            }
            .padding(16.dp),
    ) {
        Column(modifier = Modifier.padding(end = 32.dp)) {
            Text(text = typeLabel, style = FluxTheme.type.microStrong, color = colors.accent)
            Spacer(modifier = Modifier.height(12.dp))
            Text(
                text = title,
                style = FluxTheme.type.serifHeadline,
                color = colors.ink,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(modifier = Modifier.height(10.dp))
            Text(
                text = summary,
                style = FluxTheme.type.caption,
                color = colors.secondary,
                maxLines = 3,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(modifier = Modifier.height(16.dp))
            Text(text = meta, style = FluxTheme.type.meta, color = colors.secondary)
        }
        Icon(
            imageVector = FluxIcons.next,
            contentDescription = null,
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .size(19.dp),
            tint = colors.accent,
        )
    }
}

@Composable
fun FluxWorkCardThumbnail(
    typeLabel: String,
    title: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    thumbnail: (@Composable () -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    Column(
        modifier = modifier
            .widthIn(min = 150.dp)
            .heightIn(min = 267.dp)
            .background(colors.surface, shapes.r16)
            .border(1.dp, colors.line, shapes.r16)
            .fluxCardClick(onClick, shapes.r16, 16)
            .semantics(mergeDescendants = true) {
                role = Role.Button
                contentDescription = "$typeLabel，$title"
            }
            .padding(11.dp),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(171.dp)
                .clip(shapes.r12)
                .background(colors.subtle),
            contentAlignment = Alignment.Center,
        ) {
            thumbnail?.invoke()
        }
        Spacer(modifier = Modifier.height(10.dp))
        Text(
            text = title,
            style = FluxTheme.type.labelS,
            color = colors.ink,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(modifier = Modifier.height(6.dp))
        Text(text = typeLabel, style = FluxTheme.type.micro, color = colors.secondary)
    }
}

// ------------------------------------------------------- 6.3.6 只读过程卡

enum class FluxSubtaskStepStatus { Done, Running, Waiting, Failed }

data class FluxSubtaskStep(
    val title: String,
    val description: String = "",
    val status: FluxSubtaskStepStatus = FluxSubtaskStepStatus.Waiting,
)

data class FluxSubtaskTerminal(
    val label: String,
    val tone: FluxChipTone,
)

@Composable
fun FluxSubtaskCard(
    title: String,
    execution: String,
    steps: List<FluxSubtaskStep>,
    expanded: Boolean,
    onToggleExpand: () -> Unit,
    modifier: Modifier = Modifier,
    terminal: FluxSubtaskTerminal? = null,
    completedCount: Int = steps.count { it.status == FluxSubtaskStepStatus.Done },
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    Column(
        modifier = modifier
            .fillMaxWidth()
            .background(colors.surface, shapes.r18)
            .border(1.dp, colors.line, shapes.r18)
            .padding(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = title,
                style = if (expanded) FluxTheme.type.label else FluxTheme.type.labelXs,
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FluxStatusChip(text = "只读")
                if (terminal != null) {
                    FluxStatusChip(text = terminal.label, tone = terminal.tone)
                }
            }
        }
        Spacer(modifier = Modifier.height(8.dp))
        Text(
            text = if (completedCount > 0 && !expanded) {
                "$execution · 已完成 $completedCount 步"
            } else {
                execution
            },
            style = if (expanded) FluxTheme.type.caption else FluxTheme.type.meta,
            color = colors.secondary,
        )
        if (expanded) {
            Spacer(modifier = Modifier.height(10.dp))
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(1.dp)
                    .background(colors.line),
            )
        }
        Spacer(modifier = Modifier.height(12.dp))
        val visible = if (expanded) steps else steps.take(3)
        visible.forEach { step ->
            Row(modifier = Modifier.padding(vertical = 6.dp), verticalAlignment = Alignment.Top) {
                val circleColor = when (step.status) {
                    FluxSubtaskStepStatus.Done -> colors.accentBg
                    FluxSubtaskStepStatus.Failed -> colors.errorBg
                    else -> colors.subtle
                }
                Box(
                    modifier = Modifier
                        .size(if (expanded) 22.dp else 18.dp)
                        .background(circleColor, FluxTheme.shapes.pill),
                    contentAlignment = Alignment.Center,
                ) {
                    when (step.status) {
                        FluxSubtaskStepStatus.Done -> Icon(
                            FluxIcons.check,
                            contentDescription = null,
                            modifier = Modifier.size(14.dp),
                            tint = colors.accent,
                        )
                        FluxSubtaskStepStatus.Running -> Box(
                            modifier = Modifier
                                .size(6.dp)
                                .background(colors.accent, FluxTheme.shapes.pill),
                        )
                        FluxSubtaskStepStatus.Failed -> Icon(
                            FluxIcons.alert,
                            contentDescription = null,
                            modifier = Modifier.size(12.dp),
                            tint = colors.error,
                        )
                        FluxSubtaskStepStatus.Waiting -> Box(
                            modifier = Modifier
                                .size(6.dp)
                                .background(colors.muted, FluxTheme.shapes.pill),
                        )
                    }
                }
                Spacer(modifier = Modifier.width(12.dp))
                Column {
                    Text(
                        text = step.title,
                        style = if (expanded) FluxTheme.type.body else FluxTheme.type.labelXs,
                        color = colors.ink,
                    )
                    if (step.description.isNotBlank()) {
                        Text(
                            text = step.description,
                            style = FluxTheme.type.meta,
                            color = if (step.status == FluxSubtaskStepStatus.Failed) colors.error else colors.secondary,
                            maxLines = if (expanded) 3 else 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
        Spacer(modifier = Modifier.height(8.dp))
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 48.dp)
                .clickable(onClick = onToggleExpand)
                .semantics { role = Role.Button },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = if (expanded) "收起过程" else "展开过程",
                style = FluxTheme.type.metaStrong,
                color = colors.accent,
            )
            Spacer(modifier = Modifier.width(6.dp))
            Icon(
                imageVector = FluxIcons.down,
                contentDescription = null,
                modifier = Modifier
                    .size(15.dp)
                    .graphicsLayer { rotationZ = if (expanded) 180f else 0f },
                tint = colors.accent,
            )
        }
    }
}

// --------------------------------------------------- 6.3.7 关联对话卡

@Composable
fun FluxLinkedConversationCard(
    tag: String,
    title: String,
    meta: String,
    statusText: String,
    statusTone: FluxChipTone,
    onReadHistory: () -> Unit,
    onContinue: () -> Unit,
    onCopy: () -> Unit,
    modifier: Modifier = Modifier,
    continueEnabled: Boolean = true,
    continueBlockedReason: String? = null,
    onStop: (() -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    Column(
        modifier = modifier
            .fillMaxWidth()
            .background(colors.surface, shapes.r18)
            .border(1.dp, colors.line, shapes.r18)
            .padding(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = tag,
                style = FluxTheme.type.metaStrong,
                color = colors.secondary,
                modifier = Modifier.weight(1f),
            )
            FluxStatusChip(text = statusText, tone = statusTone)
        }
        Spacer(modifier = Modifier.height(10.dp))
        Text(
            text = title,
            style = FluxTheme.type.serifTitle,
            color = colors.ink,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(modifier = Modifier.height(6.dp))
        Text(text = meta, style = FluxTheme.type.meta, color = colors.secondary)
        Spacer(modifier = Modifier.height(12.dp))
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(1.dp)
                .background(colors.line),
        )
        Spacer(modifier = Modifier.height(4.dp))
        Row(modifier = Modifier.fillMaxWidth()) {
            ConversationAction("读历史", FluxIcons.history, enabled = true, onClick = onReadHistory, modifier = Modifier.weight(1f))
            ConversationAction(
                text = "接着干",
                icon = FluxIcons.play,
                enabled = continueEnabled,
                blockedReason = continueBlockedReason,
                onClick = onContinue,
                modifier = Modifier.weight(1f),
            )
            if (onStop != null) {
                ConversationAction("先停止", null, enabled = true, danger = true, onClick = onStop, modifier = Modifier.weight(1f))
            } else {
                ConversationAction("开副本", FluxIcons.copy, enabled = true, onClick = onCopy, modifier = Modifier.weight(1f))
            }
        }
    }
}

@Composable
private fun ConversationAction(
    text: String,
    icon: ImageVector?,
    enabled: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    danger: Boolean = false,
    blockedReason: String? = null,
) {
    val colors = FluxTheme.colors
    val interaction = remember { MutableInteractionSource() }
    val tint = when {
        danger -> colors.error
        !enabled -> colors.disabledInk
        else -> colors.accent
    }
    Row(
        modifier = modifier
            .heightIn(min = 56.dp)
            .clickable(
                interactionSource = interaction,
                indication = null,
                role = Role.Button,
                onClick = onClick,
            )
            .fluxPressedOverlay(interaction, filled = false, shape = FluxTheme.shapes.r12)
            .fluxFocusRing(interaction, FluxTheme.shapes.r12, cornerRadiusDp = 12)
            .fluxDisabledSemantics(enabled, blockedReason)
            .padding(horizontal = 4.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                modifier = Modifier.size(18.dp),
                tint = tint,
            )
            Spacer(modifier = Modifier.width(6.dp))
        }
        Text(text = text, style = FluxTheme.type.labelXs, color = tint)
    }
}

// ------------------------------------------------------- 6.3.8 选项卡

enum class FluxOptionCardVariant { Row, Tile }

@Composable
fun FluxOptionCard(
    title: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    description: String? = null,
    enabled: Boolean = true,
    variant: FluxOptionCardVariant = FluxOptionCardVariant.Row,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val shape = if (variant == FluxOptionCardVariant.Tile) shapes.r16 else shapes.r14
    val radius = if (variant == FluxOptionCardVariant.Tile) 16 else 14
    val background = when {
        !enabled -> colors.disabled
        selected && variant == FluxOptionCardVariant.Tile -> colors.accentBg
        selected && description != null -> colors.accentBg
        else -> colors.surface
    }
    Column(
        modifier = modifier
            .then(if (variant == FluxOptionCardVariant.Tile) Modifier.heightIn(min = 112.dp) else Modifier.fillMaxWidth())
            .background(background, shape)
            .border(
                when {
                    selected -> 1.5.dp
                    else -> 1.dp
                },
                when {
                    !enabled -> Color.Transparent
                    selected -> colors.accent
                    else -> colors.line
                },
                shape,
            )
            .clickable(
                interactionSource = interaction,
                indication = null,
                enabled = enabled,
                role = Role.RadioButton,
                onClick = onClick,
            )
            .fluxPressedOverlay(interaction, filled = false, shape = shape)
            .fluxFocusRing(interaction, shape, cornerRadiusDp = radius)
            .fluxDisabledSemantics(enabled, reason = description ?: "不可用")
            .semantics {
                role = Role.RadioButton
                this.selected = selected
            }
            .padding(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                text = title,
                style = FluxTheme.type.label,
                color = if (enabled) colors.ink else colors.disabledInk,
                modifier = Modifier.weight(1f),
            )
            if (variant == FluxOptionCardVariant.Tile && selected) {
                Icon(
                    imageVector = FluxIcons.check,
                    contentDescription = null,
                    modifier = Modifier.size(21.dp),
                    tint = colors.accent,
                )
            } else if (enabled && variant == FluxOptionCardVariant.Row) {
                FluxRadioDot(selected = selected)
            }
        }
        if (!description.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = description,
                style = FluxTheme.type.caption,
                color = if (enabled) colors.secondary else colors.disabledInk,
            )
        }
    }
}

@Composable
private fun FluxRadioDot(selected: Boolean) {
    Box(
        modifier = Modifier
            .size(18.dp)
            .border(
                1.5.dp,
                if (selected) FluxTheme.colors.accent else FluxTheme.colors.edge,
                FluxTheme.shapes.pill,
            ),
        contentAlignment = Alignment.Center,
    ) {
        if (selected) {
            Box(
                modifier = Modifier
                    .size(8.dp)
                    .background(FluxTheme.colors.accent, FluxTheme.shapes.pill),
            )
        }
    }
}

// ------------------------------------------------------- 6.3.9 结果面板

enum class FluxResultPanelState { Checking, Success, Error }

@Composable
fun FluxResultPanel(
    state: FluxResultPanelState,
    title: String,
    body: String,
    modifier: Modifier = Modifier,
    conclusion: String? = null,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val background = if (state == FluxResultPanelState.Error) colors.errorBg else colors.successBg
    val foreground = if (state == FluxResultPanelState.Error) colors.error else colors.success
    Row(
        modifier = modifier
            .fillMaxWidth()
            .background(background, shapes.r18)
            .padding(16.dp)
            .semantics(mergeDescendants = true) {
                contentDescription = "$title。$body"
            },
    ) {
        when (state) {
            FluxResultPanelState.Checking -> CircularProgressIndicator(
                modifier = Modifier.size(24.dp),
                color = colors.accent,
                trackColor = colors.success,
                strokeWidth = 2.dp,
            )
            FluxResultPanelState.Success -> Icon(
                FluxIcons.check,
                contentDescription = null,
                modifier = Modifier.size(24.dp),
                tint = foreground,
            )
            FluxResultPanelState.Error -> Icon(
                FluxIcons.alert,
                contentDescription = null,
                modifier = Modifier.size(24.dp),
                tint = foreground,
            )
        }
        Spacer(modifier = Modifier.width(17.dp))
        Column {
            Text(text = title, style = FluxTheme.type.titleM, color = foreground)
            Spacer(modifier = Modifier.height(6.dp))
            Text(text = body, style = FluxTheme.type.caption, color = colors.secondary)
            if (!conclusion.isNullOrBlank()) {
                Spacer(modifier = Modifier.height(6.dp))
                Text(text = conclusion, style = FluxTheme.type.meta, color = colors.error)
            }
        }
    }
}

// ------------------------------------------------------- 6.3.10 提示条

@Composable
fun FluxNote(
    tone: FluxChipTone,
    title: String,
    body: String,
    modifier: Modifier = Modifier,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val container = when (tone) {
        FluxChipTone.Neutral -> colors.subtle
        FluxChipTone.Accent -> colors.accentBg
        FluxChipTone.Success -> colors.successBg
        FluxChipTone.Warn -> colors.warnBg
        FluxChipTone.Error -> colors.errorBg
    }
    val foreground = when (tone) {
        FluxChipTone.Neutral -> colors.secondary
        FluxChipTone.Accent -> colors.accent
        FluxChipTone.Success -> colors.success
        FluxChipTone.Warn -> colors.warn
        FluxChipTone.Error -> colors.error
    }
    val icon = if (tone == FluxChipTone.Warn || tone == FluxChipTone.Error) FluxIcons.alert else FluxIcons.info
    Row(
        modifier = modifier
            .fillMaxWidth()
            .background(container, shapes.r14)
            .padding(start = 13.dp, top = 14.dp, end = 16.dp, bottom = 16.dp)
            .semantics(mergeDescendants = true) { contentDescription = "$title。$body" },
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            modifier = Modifier.size(18.dp),
            tint = foreground,
        )
        Spacer(modifier = Modifier.width(9.dp))
        Column {
            Text(text = title, style = FluxTheme.type.labelXs, color = foreground)
            Spacer(modifier = Modifier.height(4.dp))
            Text(text = body, style = FluxTheme.type.caption, color = foreground)
        }
    }
}

// ------------------------------------------------------- 6.3.11 状态印章

@Composable
fun FluxStateStamp(
    success: Boolean,
    title: String,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
) {
    val colors = FluxTheme.colors
    val foreground = if (success) colors.success else colors.error
    val background = if (success) colors.successBg else colors.errorBg
    Column(
        modifier = modifier.semantics(mergeDescendants = true) {
            contentDescription = buildString {
                append(title)
                if (!subtitle.isNullOrBlank()) append("。").append(subtitle)
            }
        },
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Box(
            modifier = Modifier
                .size(60.dp)
                .background(background, FluxTheme.shapes.pill),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = if (success) FluxIcons.check else FluxIcons.alert,
                contentDescription = null,
                modifier = Modifier.size(26.dp),
                tint = foreground,
            )
        }
        Spacer(modifier = Modifier.height(8.dp))
        Text(
            text = title,
            style = FluxTheme.type.serifHeadlineS,
            color = colors.ink,
            modifier = Modifier.semantics { heading() },
        )
        if (!subtitle.isNullOrBlank()) {
            Spacer(modifier = Modifier.height(6.dp))
            Text(text = subtitle, style = FluxTheme.type.caption, color = colors.secondary)
        }
    }
}

// ------------------------------------------------------- 6.3.12 空态插画

enum class FluxEmptyIllustrationVariant { Paper, Icon }

@Composable
fun FluxEmptyIllustration(
    variant: FluxEmptyIllustrationVariant,
    modifier: Modifier = Modifier,
    icon: ImageVector? = null,
) {
    val colors = FluxTheme.colors
    if (variant == FluxEmptyIllustrationVariant.Icon) {
        Box(
            modifier = modifier
                .size(120.dp)
                .background(colors.subtle, FluxTheme.shapes.pill),
            contentAlignment = Alignment.Center,
        ) {
            if (icon != null) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    modifier = Modifier.size(48.dp),
                    tint = colors.accent,
                )
            }
        }
        return
    }
    Box(
        modifier = modifier
            .size(152.dp)
            .background(colors.subtle, FluxTheme.shapes.pill),
        contentAlignment = Alignment.Center,
    ) {
        // 后纸
        Box(
            modifier = Modifier
                .offset(x = (-10).dp, y = (-8).dp)
                .size(width = 86.dp, height = 112.dp)
                .background(colors.surface, FluxTheme.shapes.r9)
                .border(1.dp, colors.line, FluxTheme.shapes.r9),
        )
        // 前纸
        Box(
            modifier = Modifier
                .offset(x = 10.dp, y = 9.dp)
                .size(width = 86.dp, height = 112.dp)
                .background(colors.canvas, FluxTheme.shapes.r9)
                .border(1.dp, colors.edge, FluxTheme.shapes.r9),
        ) {
            Canvas(modifier = Modifier.fillMaxSize()) {
                val startX = size.width * 0.18f
                val widths = listOf(52f, 40f, 27f)
                widths.forEachIndexed { index, w ->
                    drawLine(
                        color = if (index == 0) colors.accent else colors.line,
                        start = Offset(startX, size.height * (0.28f + index * 0.12f)),
                        end = Offset(startX + w.dp.toPx(), size.height * (0.28f + index * 0.12f)),
                        strokeWidth = 2.dp.toPx(),
                    )
                }
            }
            // 右下角 40 dp 圆 + plus，强调「新建」。
            Box(
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .offset(x = 10.dp, y = 10.dp)
                    .size(40.dp)
                    .background(colors.accent, FluxTheme.shapes.pill),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = FluxIcons.plus,
                    contentDescription = null,
                    modifier = Modifier.size(22.dp),
                    tint = colors.onAccent,
                )
            }
        }
    }
}
