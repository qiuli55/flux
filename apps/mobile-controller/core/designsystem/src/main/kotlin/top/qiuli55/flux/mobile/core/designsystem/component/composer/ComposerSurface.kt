package top.qiuli55.flux.mobile.core.designsystem.component.composer

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxDisabledSemantics
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxFocusRing
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxPressedOverlay
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/**
 * 6.8 输入区外观（FE-01 只做无状态外观与插槽）。
 *
 * 任何草稿、上传、执行设置、发送逻辑都归 FE-08；宿主页面只能拿
 * `ComposerFactory.Composer`，不得直接拼装本组件（ENGINEERING 5.2.2）。
 *
 * 插槽从下到上依次为：输入框（[field] + [leading] / [trailing]）→ 执行设置芯片行
 * （[engineBarSlot]）→ 本次选择标签（[chipsSlot]）→ 说明行（[hintSlot]）→
 * 附件预览（[attachmentsSlot]）。
 */
@Composable
fun ComposerSurface(
    field: @Composable () -> Unit,
    modifier: Modifier = Modifier,
    focused: Boolean = false,
    chipsSlot: (@Composable () -> Unit)? = null,
    attachmentsSlot: (@Composable () -> Unit)? = null,
    hintSlot: (@Composable () -> Unit)? = null,
    engineBarSlot: (@Composable () -> Unit)? = null,
    leading: (@Composable () -> Unit)? = null,
    trailing: (@Composable () -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    Column(modifier = modifier.fillMaxWidth()) {
        if (attachmentsSlot != null) {
            attachmentsSlot()
        }
        if (hintSlot != null) {
            hintSlot()
            Spacer(modifier = Modifier.height(8.dp))
        }
        if (chipsSlot != null) {
            chipsSlot()
            Spacer(modifier = Modifier.height(8.dp))
        }
        if (engineBarSlot != null) {
            engineBarSlot()
            Spacer(modifier = Modifier.height(12.dp))
        }
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 79.dp)
                .background(colors.surface, shapes.r18)
                .border(1.dp, if (focused) colors.edge else colors.line, shapes.r18)
                .padding(start = 12.dp, end = 13.dp, top = 12.dp, bottom = 11.dp),
            verticalAlignment = Alignment.Bottom,
        ) {
            leading?.invoke()
            Column(
                modifier = Modifier
                    .weight(1f)
                    .padding(horizontal = 6.dp),
            ) {
                field()
            }
            trailing?.invoke()
        }
    }
}

/** 6.8.2 执行设置芯片行：芯片由调用方给出，这里只负责间距与横向排布。 */
@Composable
fun FluxEngineBar(
    modifier: Modifier = Modifier,
    content: @Composable RowScope.() -> Unit,
) {
    Row(
        modifier = modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        content()
    }
}

/**
 * 6.8.1 发送按钮外观：40 × 33、圆角 10；发送中显示 16 dp 进度环。
 * 发送可用性与点击行为由 FE-08 决定，这里只接收 [canSend]。
 */
@Composable
fun FluxComposerSendButton(
    canSend: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    sending: Boolean = false,
) {
    val colors = FluxTheme.colors
    val interaction = remember { MutableInteractionSource() }
    val enabled = canSend && !sending
    Box(
        modifier = modifier
            .size(width = 40.dp, height = 33.dp)
            .background(
                if (canSend) colors.accent else colors.disabled,
                FluxTheme.shapes.r10,
            )
            .clickable(
                interactionSource = interaction,
                indication = null,
                enabled = enabled,
                role = Role.Button,
                onClick = onClick,
            )
            .fluxPressedOverlay(interaction, filled = true, shape = FluxTheme.shapes.r10)
            .fluxFocusRing(interaction, FluxTheme.shapes.r10, cornerRadiusDp = 10)
            .fluxDisabledSemantics(enabled, reason = "不可用，请先输入内容")
            .semantics {
                contentDescription = "发送"
                if (!canSend) stateDescription = "不可用，请先输入内容"
            },
        contentAlignment = Alignment.Center,
    ) {
        if (sending) {
            CircularProgressIndicator(
                modifier = Modifier.size(16.dp),
                color = colors.onAccent,
                strokeWidth = 2.dp,
            )
        } else {
            Icon(
                imageVector = FluxIcons.send,
                contentDescription = null,
                modifier = Modifier.size(18.dp),
                tint = if (canSend) colors.onAccent else colors.disabledInk,
            )
        }
    }
}

/** 6.8.3 附件预览行：横向滚动由调用方提供（LazyRow / Row + scroll）。 */
@Composable
fun FluxComposerAttachmentRow(
    modifier: Modifier = Modifier,
    content: @Composable () -> Unit,
) {
    Row(
        modifier = modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        content()
    }
}

/** 单行说明（如「只切换下一次请求，不替换正在进行的任务。」）。 */
@Composable
fun FluxComposerHint(text: String, modifier: Modifier = Modifier) {
    Box(modifier = modifier.padding(horizontal = 20.dp)) {
        Text(
            text = text,
            style = FluxTheme.type.micro,
            color = FluxTheme.colors.secondary,
            maxLines = 1,
        )
    }
}

/** 输入区左侧的「加号 / 麦克风说明」热区（视觉尺寸由图标与文字决定）。 */
@Composable
fun FluxComposerLeadingAction(
    icon: androidx.compose.ui.graphics.vector.ImageVector,
    contentDescription: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val interaction = remember { MutableInteractionSource() }
    Box(
        modifier = modifier
            .size(48.dp)
            .clickable(
                interactionSource = interaction,
                indication = null,
                role = Role.Button,
                onClick = onClick,
            )
            .fluxFocusRing(interaction, FluxTheme.shapes.r10, cornerRadiusDp = 10)
            .semantics { this.contentDescription = contentDescription },
        contentAlignment = Alignment.Center,
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            modifier = Modifier.size(22.dp),
            tint = FluxTheme.colors.secondary,
        )
    }
}
