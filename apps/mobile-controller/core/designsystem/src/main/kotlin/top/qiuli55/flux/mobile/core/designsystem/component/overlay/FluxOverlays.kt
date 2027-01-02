package top.qiuli55.flux.mobile.core.designsystem.component.overlay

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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Popup
import androidx.compose.ui.window.PopupProperties
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxIconButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxIconButtonVariant
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxPanelButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxTextButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButtonVariant
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxFocusRing
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxPressedOverlay
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

// ---------------------------------------------------------------- 6.9.1 遮罩

@Composable
fun FluxScrim(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    visible: Boolean = true,
) {
    if (!visible) return
    val interaction = remember { MutableInteractionSource() }
    Box(
        modifier = modifier
            .fillMaxSize()
            .background(FluxTheme.colors.scrim)
            .clickable(
                interactionSource = interaction,
                indication = null,
                onClick = onClick,
            )
            .semantics { contentDescription = "关闭浮层" },
    )
}

// ------------------------------------------------------- 6.9.2 锚定轻弹层

@Composable
fun FluxAnchoredPopover(
    visible: Boolean,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
    offsetY: Int = 0,
    inlinePreview: Boolean = false,
    content: @Composable ColumnScope.() -> Unit,
) {
    if (!visible) return
    val panel: @Composable () -> Unit = {
        Column(
            modifier = modifier
                .widthIn(min = 240.dp, max = 340.dp)
                .background(FluxTheme.colors.raised, FluxTheme.shapes.r18)
                .border(1.dp, FluxTheme.colors.edge, FluxTheme.shapes.r18)
                .padding(start = 17.dp, end = 17.dp, top = 18.dp, bottom = 12.dp),
            content = content,
        )
    }
    if (inlinePreview) {
        Box(modifier = Modifier) { panel() }
        return
    }
    Popup(
        alignment = Alignment.TopEnd,
        offset = IntOffset(x = 0, y = offsetY),
        onDismissRequest = onDismiss,
        properties = PopupProperties(focusable = true),
    ) {
        panel()
    }
}

// ------------------------------------------------------------ 6.9.3 下拉菜单

data class FluxMenuItem(
    val text: String,
    val icon: ImageVector? = null,
    val danger: Boolean = false,
    val enabled: Boolean = true,
)

@Composable
fun FluxMenu(
    visible: Boolean,
    items: List<FluxMenuItem>,
    onItemClick: (Int) -> Unit,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier,
    selectedIndex: Int = -1,
    inlinePreview: Boolean = false,
) {
    if (!visible) return
    val panel: @Composable () -> Unit = {
        Column(
            modifier = modifier
                .widthIn(min = 160.dp, max = 280.dp)
                .background(FluxTheme.colors.raised, FluxTheme.shapes.r14)
                .border(1.dp, FluxTheme.colors.edge, FluxTheme.shapes.r14)
                .padding(vertical = 6.dp),
        ) {
            items.forEachIndexed { index, item ->
                val interaction = remember(item) { MutableInteractionSource() }
                val color = when {
                    !item.enabled -> FluxTheme.colors.disabledInk
                    item.danger -> FluxTheme.colors.error
                    else -> FluxTheme.colors.ink
                }
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 48.dp)
                        .clickable(
                            interactionSource = interaction,
                            indication = null,
                            enabled = item.enabled,
                            role = Role.Button,
                            onClick = { onItemClick(index) },
                        )
                        .fluxPressedOverlay(interaction, filled = false, shape = FluxTheme.shapes.r7)
                        .fluxFocusRing(interaction, FluxTheme.shapes.r7, cornerRadiusDp = 7)
                        .padding(horizontal = 16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (item.icon != null) {
                        Icon(
                            imageVector = item.icon,
                            contentDescription = null,
                            modifier = Modifier.size(20.dp),
                            tint = color,
                        )
                        Spacer(modifier = Modifier.width(12.dp))
                    }
                    Text(
                        text = item.text,
                        style = FluxTheme.type.body,
                        color = color,
                        modifier = Modifier.weight(1f),
                    )
                    if (index == selectedIndex) {
                        Icon(
                            imageVector = FluxIcons.check,
                            contentDescription = null,
                            modifier = Modifier.size(18.dp),
                            tint = FluxTheme.colors.accent,
                        )
                    }
                }
            }
        }
    }
    if (inlinePreview) {
        Box(modifier = Modifier) { panel() }
        return
    }
    Popup(
        alignment = Alignment.TopStart,
        offset = IntOffset(0, 48),
        onDismissRequest = onDismiss,
        properties = PopupProperties(focusable = true),
    ) {
        panel()
    }
}

// ---------------------------------------------------- 6.9.4 输入区浮层

@Composable
fun FluxComposerPopover(
    visible: Boolean,
    title: String,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
    inlinePreview: Boolean = false,
    content: @Composable ColumnScope.() -> Unit,
) {
    if (!visible) return
    val panel: @Composable () -> Unit = {
        Column(
            modifier = modifier
                .widthIn(max = 380.dp)
                .background(FluxTheme.colors.raised, FluxTheme.shapes.r20)
                .border(1.dp, FluxTheme.colors.edge, FluxTheme.shapes.r20)
                .padding(16.dp)
                .semantics { paneTitle = title },
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    text = title,
                    style = FluxTheme.type.titleM,
                    color = FluxTheme.colors.ink,
                    modifier = Modifier.weight(1f),
                )
                FluxIconButton(
                    icon = FluxIcons.close,
                    contentDescription = "关闭",
                    onClick = onClose,
                    variant = FluxIconButtonVariant.Bare,
                )
            }
            content()
        }
    }
    if (inlinePreview) {
        Box(modifier = Modifier) { panel() }
        return
    }
    Popup(
        alignment = Alignment.BottomCenter,
        onDismissRequest = onClose,
        properties = PopupProperties(focusable = true),
    ) {
        panel()
    }
}

// ---------------------------------------------------- 6.9.5 确认面板

@Composable
fun FluxConfirmPanel(
    visible: Boolean,
    title: String,
    body: String,
    confirmText: String,
    onConfirm: () -> Unit,
    cancelText: String,
    onCancel: () -> Unit,
    modifier: Modifier = Modifier,
    onScrimClick: (() -> Unit)? = onCancel,
) {
    if (!visible) return
    Box(modifier = modifier.fillMaxSize()) {
        FluxScrim(onClick = { onScrimClick?.invoke() }, visible = onScrimClick != null)
        Column(
            modifier = Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 24.dp)
                .background(FluxTheme.colors.raised, FluxTheme.shapes.r20)
                .border(1.dp, FluxTheme.colors.edge, FluxTheme.shapes.r20)
                .padding(16.dp)
                .semantics { paneTitle = title },
        ) {
            Text(text = title, style = FluxTheme.type.serifHeadline, color = FluxTheme.colors.ink)
            Spacer(modifier = Modifier.height(10.dp))
            Text(text = body, style = FluxTheme.type.bodyS, color = FluxTheme.colors.secondary)
            Spacer(modifier = Modifier.height(20.dp))
            FluxPanelButton(text = confirmText, onClick = onConfirm)
            Spacer(modifier = Modifier.height(4.dp))
            Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                FluxTextButton(text = cancelText, onClick = onCancel)
            }
        }
    }
}

// ---------------------------------------------------- 6.9.6 通用对话框

@Composable
fun FluxDialog(
    visible: Boolean,
    title: String,
    body: String,
    primaryText: String,
    onPrimary: () -> Unit,
    modifier: Modifier = Modifier,
    secondaryText: String? = null,
    onSecondary: (() -> Unit)? = null,
    cancelText: String? = null,
    onCancel: (() -> Unit)? = null,
    danger: Boolean = false,
    dismissOnOutside: Boolean = true,
) {
    if (!visible) return
    Box(modifier = modifier.fillMaxSize()) {
        FluxScrim(
            onClick = { if (dismissOnOutside) onCancel?.invoke() },
            visible = dismissOnOutside,
        )
        Column(
            modifier = Modifier
                .align(Alignment.Center)
                .widthIn(max = 400.dp)
                .fillMaxWidth()
                .padding(horizontal = 24.dp)
                .background(FluxTheme.colors.raised, FluxTheme.shapes.r20)
                .border(1.dp, FluxTheme.colors.edge, FluxTheme.shapes.r20)
                .padding(24.dp)
                .semantics { paneTitle = title },
        ) {
            Text(text = title, style = FluxTheme.type.serifHeadlineS, color = FluxTheme.colors.ink)
            Spacer(modifier = Modifier.height(12.dp))
            Text(text = body, style = FluxTheme.type.bodyS, color = FluxTheme.colors.secondary)
            Spacer(modifier = Modifier.height(24.dp))
            FluxPanelButton(
                text = primaryText,
                onClick = onPrimary,
                variant = if (danger) FluxButtonVariant.Danger else FluxButtonVariant.Primary,
            )
            if (secondaryText != null && onSecondary != null) {
                Spacer(modifier = Modifier.height(8.dp))
                FluxPanelButton(
                    text = secondaryText,
                    onClick = onSecondary,
                    variant = FluxButtonVariant.Secondary,
                )
            }
            if (cancelText != null && onCancel != null) {
                Spacer(modifier = Modifier.height(4.dp))
                Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                    FluxTextButton(text = cancelText, onClick = onCancel)
                }
            }
        }
    }
}

// ------------------------------------------------------------ 6.9.7 Toast

enum class FluxToastStatus { None, Success, Error }

@Composable
fun FluxToast(
    message: String,
    modifier: Modifier = Modifier,
    status: FluxToastStatus = FluxToastStatus.None,
    actionText: String? = null,
    onAction: (() -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .background(colors.raised, FluxTheme.shapes.r14)
            .border(1.dp, colors.edge, FluxTheme.shapes.r14)
            .padding(start = 16.dp, end = if (actionText != null) 4.dp else 16.dp, top = 8.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        when (status) {
            FluxToastStatus.None -> Unit
            FluxToastStatus.Success -> {
                Icon(
                    imageVector = FluxIcons.check,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                    tint = colors.success,
                )
                Spacer(modifier = Modifier.width(8.dp))
            }
            FluxToastStatus.Error -> {
                Icon(
                    imageVector = FluxIcons.alert,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                    tint = colors.error,
                )
                Spacer(modifier = Modifier.width(8.dp))
            }
        }
        Text(
            text = message,
            style = FluxTheme.type.bodyS,
            color = colors.ink,
            modifier = Modifier.weight(1f),
        )
        if (actionText != null && onAction != null) {
            Spacer(modifier = Modifier.width(8.dp))
            FluxTextButton(text = actionText, onClick = onAction)
        }
    }
}
