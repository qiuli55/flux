package top.qiuli55.flux.mobile.core.designsystem.component.list

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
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
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxTextButton
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxChipTone
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxDisabledSemantics
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxFocusRing
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxPressedOverlay
import top.qiuli55.flux.mobile.core.designsystem.component.input.FluxRadio
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 6.7.1 节标题：左侧 captionStrong，右侧可点击动作或不可点击说明。 */
@Composable
fun FluxSectionHeader(
    title: String,
    modifier: Modifier = Modifier,
    actionText: String? = null,
    onAction: (() -> Unit)? = null,
    note: String? = null,
) {
    val colors = FluxTheme.colors
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 20.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = title,
            style = FluxTheme.type.captionStrong,
            color = colors.secondary,
            modifier = Modifier.weight(1f),
        )
        when {
            actionText != null && onAction != null -> FluxTextButton(text = actionText, onClick = onAction)
            note != null -> Text(text = note, style = FluxTheme.type.caption, color = colors.muted)
        }
    }
}

/** 6.7.2 设置行：79 dp 最小高，图标块 36、圆角 10。 */
@Composable
fun FluxSettingRow(
    icon: ImageVector,
    title: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    valueText: String? = null,
    valueColor: Color? = null,
    showArrow: Boolean = true,
    isLast: Boolean = false,
    enabled: Boolean = true,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 79.dp)
                .clickable(
                    interactionSource = interaction,
                    indication = null,
                    enabled = enabled,
                    role = Role.Button,
                    onClick = onClick,
                )
                .fluxPressedOverlay(interaction, filled = false, shape = shapes.r7)
                .fluxFocusRing(interaction, shapes.r7, cornerRadiusDp = 7)
                .fluxDisabledSemantics(enabled, reason = "不可用")
                .padding(start = 28.dp, end = 36.dp, top = 12.dp, bottom = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .size(36.dp)
                    .background(colors.subtle, shapes.r10),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    modifier = Modifier.size(20.dp),
                    tint = colors.secondary,
                )
            }
            Spacer(modifier = Modifier.width(13.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    style = FluxTheme.type.label,
                    color = if (enabled) colors.ink else colors.disabledInk,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (!subtitle.isNullOrBlank()) {
                    Spacer(modifier = Modifier.height(3.dp))
                    Text(
                        text = subtitle,
                        style = FluxTheme.type.caption,
                        color = colors.secondary,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            if (valueText != null) {
                Spacer(modifier = Modifier.width(12.dp))
                Text(
                    text = valueText,
                    style = FluxTheme.type.meta,
                    color = valueColor ?: colors.secondary,
                    maxLines = 1,
                )
            }
            if (showArrow) {
                Spacer(modifier = Modifier.width(8.dp))
                Icon(
                    imageVector = FluxIcons.next,
                    contentDescription = null,
                    modifier = Modifier.size(15.dp),
                    tint = colors.muted,
                )
            }
        }
        if (!isLast) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = 28.dp, end = 36.dp)
                    .height(1.dp)
                    .background(colors.line),
            )
        }
    }
}

/** 6.7.3 选项行：浮层内单选，不可选时仍可聚焦并说明原因。 */
@Composable
fun FluxOptionRow(
    title: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    description: String? = null,
    selectable: Boolean = true,
    statusText: String? = null,
    statusTone: FluxChipTone? = null,
    isLast: Boolean = false,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val descriptionColor = when (statusTone) {
        FluxChipTone.Success -> colors.success
        FluxChipTone.Warn -> colors.warn
        FluxChipTone.Error -> colors.error
        else -> colors.secondary
    }
    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 77.dp)
                .clickable(
                    interactionSource = interaction,
                    indication = null,
                    role = Role.RadioButton,
                    onClick = onClick,
                )
                .fluxPressedOverlay(interaction, filled = false, shape = shapes.r7)
                .fluxFocusRing(interaction, shapes.r7, cornerRadiusDp = 7)
                .semantics {
                    role = Role.RadioButton
                    this.selected = selected
                    if (!selectable) stateDescription = "当前不可选"
                }
                .padding(start = 19.dp, end = 12.dp, top = 10.dp, bottom = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = title,
                    style = FluxTheme.type.label,
                    color = if (selectable) colors.ink else colors.muted,
                )
                val detail = statusText ?: description
                if (!detail.isNullOrBlank()) {
                    Spacer(modifier = Modifier.height(3.dp))
                    Text(
                        text = detail,
                        style = FluxTheme.type.meta,
                        color = descriptionColor,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            if (selectable) {
                Spacer(modifier = Modifier.width(12.dp))
                FluxRadio(selected = selected)
            }
        }
        if (!isLast) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp)
                    .height(1.dp)
                    .background(colors.line),
            )
        }
    }
}
