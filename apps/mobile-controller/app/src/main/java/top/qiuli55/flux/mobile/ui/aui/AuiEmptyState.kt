package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/**
 * affectUI EmptyState 的 Compose 版：弱底图标块 + 标题 + 一句说明 + 首个动作。
 *
 * [bare] 为 true 时不画外框，用于面板/整页里唯一的空态；[action] 放一个主按钮或文字按钮。
 */
@Composable
fun AuiEmptyState(
    title: String,
    modifier: Modifier = Modifier,
    text: String? = null,
    bare: Boolean = false,
    icon: ImageVector? = Icons.Outlined.Inbox,
    action: (@Composable () -> Unit)? = null,
) {
    val shape = FluxTheme.shapes.r12
    Column(
        modifier
            .fillMaxWidth()
            .then(
                if (bare) {
                    Modifier
                } else {
                    Modifier
                        .clip(shape)
                        .border(1.dp, FluxTheme.colors.line, shape)
                        .padding(horizontal = 20.dp, vertical = 24.dp)
                },
            )
            .padding(horizontal = if (bare) 12.dp else 0.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        if (icon != null) {
            Box(
                modifier = Modifier
                    .size(44.dp)
                    .clip(FluxTheme.shapes.r12)
                    .background(FluxTheme.colors.subtle),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    icon,
                    contentDescription = null,
                    tint = FluxTheme.colors.muted,
                    modifier = Modifier.size(20.dp),
                )
            }
            Spacer(Modifier.height(12.dp))
        }
        Text(
            text = title,
            style = FluxTheme.type.titleS,
            color = FluxTheme.colors.ink,
            textAlign = TextAlign.Center,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
        )
        if (!text.isNullOrBlank()) {
            Spacer(Modifier.height(6.dp))
            Text(
                text = text,
                style = FluxTheme.type.bodyS,
                color = FluxTheme.colors.secondary,
                textAlign = TextAlign.Center,
                maxLines = 3,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.widthIn(max = 300.dp),
            )
        }
        if (action != null) {
            Spacer(Modifier.height(16.dp))
            action()
        }
    }
}
