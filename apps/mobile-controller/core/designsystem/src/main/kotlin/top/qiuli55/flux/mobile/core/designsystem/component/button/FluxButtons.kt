package top.qiuli55.flux.mobile.core.designsystem.component.button

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.R
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxDisabledSemantics
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxFocusRing
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxPressedOverlay
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 01 第 6.1.1–6.1.4 节：主 / 次 / 危险 / 色调按钮。 */
enum class FluxButtonVariant {
    Primary,
    Secondary,
    Danger,
    Tonal,
}

/** 加载表现：短操作保留文字只换进度环；长操作按禁用样式并换进行中文案。 */
enum class FluxButtonLoading {
    None,
    Short,
    Long,
}

/** 6.1.5 紧凑按钮与 6.1.6 面板内按钮共用的视觉参数。 */
private data class ButtonMetrics(
    val minHeight: Int,
    val horizontalPadding: Int,
    val minWidth: Int,
    val fillWidth: Boolean = false,
)

private val DefaultMetrics = ButtonMetrics(minHeight = 50, horizontalPadding = 20, minWidth = 88)
private val CompactMetrics = ButtonMetrics(minHeight = 40, horizontalPadding = 16, minWidth = 72)
private val PanelMetrics = ButtonMetrics(
    minHeight = 46,
    horizontalPadding = 20,
    minWidth = 88,
    fillWidth = true,
)

@Composable
fun FluxButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    variant: FluxButtonVariant = FluxButtonVariant.Primary,
    icon: ImageVector? = null,
    enabled: Boolean = true,
    loading: FluxButtonLoading = FluxButtonLoading.None,
    loadingText: String? = null,
) {
    FluxButtonImpl(
        text = text,
        onClick = onClick,
        modifier = modifier,
        variant = variant,
        icon = icon,
        enabled = enabled,
        loading = loading,
        loadingText = loadingText,
        metrics = DefaultMetrics,
    )
}

@Composable
fun FluxCompactButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    primary: Boolean = true,
    enabled: Boolean = true,
    loading: Boolean = false,
) {
    FluxButtonImpl(
        text = text,
        onClick = onClick,
        modifier = modifier,
        variant = if (primary) FluxButtonVariant.Primary else FluxButtonVariant.Secondary,
        icon = null,
        enabled = enabled,
        loading = if (loading) FluxButtonLoading.Short else FluxButtonLoading.None,
        loadingText = null,
        metrics = CompactMetrics,
    )
}

@Composable
fun FluxPanelButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    variant: FluxButtonVariant = FluxButtonVariant.Primary,
    enabled: Boolean = true,
    loading: FluxButtonLoading = FluxButtonLoading.None,
) {
    FluxButtonImpl(
        text = text,
        onClick = onClick,
        modifier = modifier,
        variant = variant,
        icon = null,
        enabled = enabled,
        loading = loading,
        loadingText = null,
        metrics = PanelMetrics,
    )
}

@Composable
private fun FluxButtonImpl(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier,
    variant: FluxButtonVariant,
    icon: ImageVector?,
    enabled: Boolean,
    loading: FluxButtonLoading,
    loadingText: String?,
    metrics: ButtonMetrics,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val longLoading = loading == FluxButtonLoading.Long
    val visualEnabled = enabled && !longLoading
    val filled = variant == FluxButtonVariant.Primary || variant == FluxButtonVariant.Danger
    val background = when {
        !visualEnabled -> colors.disabled
        variant == FluxButtonVariant.Primary -> colors.accent
        variant == FluxButtonVariant.Secondary -> colors.surface
        variant == FluxButtonVariant.Danger -> colors.errorBg
        else -> colors.accentBg
    }
    val foreground = when {
        !visualEnabled -> colors.disabledInk
        variant == FluxButtonVariant.Primary -> colors.onAccent
        variant == FluxButtonVariant.Secondary -> colors.accent
        variant == FluxButtonVariant.Danger -> colors.error
        else -> colors.accent
    }
    val label = if (longLoading && !loadingText.isNullOrBlank()) loadingText else text
    val disabledReason = stringResource(R.string.ds_unavailable)
    val clickable = enabled && loading == FluxButtonLoading.None

    val base = modifier
        .then(if (metrics.fillWidth) Modifier.fillMaxWidth() else Modifier)
        .defaultMinSize(minWidth = metrics.minWidth.dp, minHeight = metrics.minHeight.dp)
        .background(background, shapes.r14)
        .clickable(
            interactionSource = interaction,
            indication = null,
            enabled = clickable,
            role = Role.Button,
            onClick = onClick,
        )
        .fluxPressedOverlay(interaction, filled = filled, shape = shapes.r14)
        .then(
            if (variant == FluxButtonVariant.Secondary && visualEnabled) {
                Modifier.border(1.dp, colors.line, shapes.r14)
            } else {
                Modifier
            }
        )
        .fluxFocusRing(interaction, shapes.r14, cornerRadiusDp = 14)
        .fluxDisabledSemantics(enabled = clickable, reason = disabledReason)
        .padding(horizontal = metrics.horizontalPadding.dp, vertical = 10.dp)

    Row(
        modifier = base,
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (loading == FluxButtonLoading.Short) {
            CircularProgressIndicator(
                modifier = Modifier.size(20.dp),
                color = foreground,
                strokeWidth = 2.dp,
            )
            if (label.isNotEmpty()) {
                Box(modifier = Modifier.size(width = 6.dp, height = 1.dp))
            }
        } else if (icon != null) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                modifier = Modifier.size(20.dp),
                tint = foreground,
            )
            Box(modifier = Modifier.size(width = 6.dp, height = 1.dp))
        }
        Text(text = label, style = FluxTheme.type.labelS, color = foreground)
    }
}

/** 01 第 6.1.7 节：文字按钮。 */
@Composable
fun FluxTextButton(
    text: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    danger: Boolean = false,
    enabled: Boolean = true,
) {
    val colors = FluxTheme.colors
    val interaction = remember { MutableInteractionSource() }
    val foreground = when {
        !enabled -> colors.disabledInk
        danger -> colors.error
        else -> colors.accent
    }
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
            .fluxPressedOverlay(interaction, filled = false, shape = FluxTheme.shapes.r12)
            .fluxFocusRing(interaction, FluxTheme.shapes.r12, cornerRadiusDp = 12)
            .fluxDisabledSemantics(enabled = enabled, reason = stringResource(R.string.ds_unavailable))
            .padding(horizontal = 12.dp, vertical = 12.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(text = text, style = FluxTheme.type.labelXs, color = foreground)
    }
}

/** 6.1.8 图标按钮的三个变体。 */
enum class FluxIconButtonVariant {
    Surface,
    Accent,
    Bare,
}

@Composable
fun FluxIconButton(
    icon: ImageVector,
    contentDescription: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    variant: FluxIconButtonVariant = FluxIconButtonVariant.Surface,
    enabled: Boolean = true,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val background = when {
        !enabled -> colors.disabled
        variant == FluxIconButtonVariant.Surface -> colors.surface
        variant == FluxIconButtonVariant.Accent -> colors.accentBg
        else -> Color.Transparent
    }
    val tint = when {
        !enabled -> colors.disabledInk
        variant == FluxIconButtonVariant.Accent -> colors.accent
        variant == FluxIconButtonVariant.Bare -> colors.ink
        else -> colors.ink
    }
    Box(
        modifier = modifier
            .size(48.dp)
            .clickable(
                interactionSource = interaction,
                indication = null,
                enabled = enabled,
                role = Role.Button,
                onClick = onClick,
            )
            .fluxFocusRing(interaction, shapes.r14, cornerRadiusDp = 14)
            .fluxDisabledSemantics(enabled = enabled, reason = stringResource(R.string.ds_unavailable)),
        contentAlignment = Alignment.Center,
    ) {
        Box(
            modifier = Modifier
                .size(44.dp)
                .then(if (variant == FluxIconButtonVariant.Bare) Modifier else Modifier.background(background, shapes.r14))
                .fluxPressedOverlay(interaction, filled = false, shape = shapes.r14),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = icon,
                contentDescription = contentDescription,
                modifier = Modifier.size(22.dp),
                tint = tint,
            )
        }
    }
}

/** 6.1.9 悬浮新建按钮：60 × 60、圆角 21。 */
@Composable
fun FluxNewChatFab(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    contentDescription: String = stringResource(R.string.ds_new_chat),
) {
    val interaction = remember { MutableInteractionSource() }
    Box(
        modifier = modifier
            .size(60.dp)
            .background(FluxTheme.colors.accent, FluxTheme.shapes.r21)
            .clickable(
                interactionSource = interaction,
                indication = null,
                role = Role.Button,
                onClick = onClick,
            )
            .fluxPressedOverlay(interaction, filled = true, shape = FluxTheme.shapes.r21)
            .fluxFocusRing(interaction, FluxTheme.shapes.r21, cornerRadiusDp = 21),
        contentAlignment = Alignment.Center,
    ) {
        Icon(
            imageVector = FluxIcons.plus,
            contentDescription = contentDescription,
            modifier = Modifier.size(24.dp),
            tint = FluxTheme.colors.onAccent,
        )
    }
}

/** 6.1.10 助理切换按钮：90 × 44（最大 140），热区高 48。 */
@Composable
fun FluxAssistantSwitchButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    expanded: Boolean = false,
    currentAssistant: String? = null,
    enabled: Boolean = true,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val description = if (currentAssistant.isNullOrBlank()) {
        stringResource(R.string.ds_assistant_switch)
    } else {
        "${stringResource(R.string.ds_assistant_switch)}，当前：$currentAssistant"
    }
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
            .fluxFocusRing(interaction, shapes.r13, cornerRadiusDp = 13)
            .fluxDisabledSemantics(enabled = enabled, reason = stringResource(R.string.ds_unavailable))
            .semantics {
                role = Role.Button
                contentDescription = description
                stateDescription = if (expanded) "已展开" else "已收起"
            },
        contentAlignment = Alignment.Center,
    ) {
        Row(
            modifier = Modifier
                .widthIn(min = 90.dp, max = 140.dp)
                .defaultMinSize(minHeight = 44.dp)
                .background(
                    if (enabled) colors.accentBg else colors.disabled,
                    shapes.r13,
                )
                .then(
                    if (expanded) Modifier.border(1.5.dp, colors.accent, shapes.r13) else Modifier
                )
                .fluxPressedOverlay(interaction, filled = false, shape = shapes.r13)
                .padding(start = 16.dp, end = 12.dp, top = 10.dp, bottom = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = stringResource(R.string.ds_assistant),
                style = FluxTheme.type.labelXs,
                color = if (enabled) colors.accent else colors.disabledInk,
            )
            Box(modifier = Modifier.size(width = 6.dp, height = 1.dp))
            Icon(
                imageVector = FluxIcons.down,
                contentDescription = null,
                modifier = Modifier
                    .size(17.dp)
                    .graphicsLayer { rotationZ = if (expanded) 180f else 0f },
                tint = if (enabled) colors.accent else colors.disabledInk,
            )
        }
    }
}
