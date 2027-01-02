package top.qiuli55.flux.mobile.core.designsystem.component.nav

import androidx.compose.foundation.background
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.CollectionInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.collectionInfo
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.R
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 一级页三个 Tab，顺序固定为「对话 / 创作 / 我的」。 */
enum class FluxBottomTab { Chat, Create, Me }

/**
 * 6.5 底部导航：高 78、`color.surface`、顶部 1 dp 分隔线。
 *
 * 文案唯一来源在本模块 strings.xml（`ds_bottom_nav_*`），FE-02 直接复用，
 * 不再重复定义。TalkBack 角色为 Tab，并通过 selected 表达选中。
 */
@Composable
fun FluxBottomNav(
    selected: FluxBottomTab,
    onSelected: (FluxBottomTab) -> Unit,
    modifier: Modifier = Modifier,
    hasUnreadOnMe: Boolean = false,
) {
    val colors = FluxTheme.colors
    Column(modifier = modifier.fillMaxWidth().background(colors.surface)) {
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .height(1.dp)
                .background(colors.line),
        )
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(77.dp)
                .semantics { collectionInfo = CollectionInfo(rowCount = 1, columnCount = 3) },
        ) {
            FluxBottomNavItem(
                tab = FluxBottomTab.Chat,
                label = stringResource(R.string.ds_bottom_nav_chat),
                icon = FluxIcons.chat,
                selected = selected == FluxBottomTab.Chat,
                onClick = { onSelected(FluxBottomTab.Chat) },
                modifier = Modifier.weight(1f),
            )
            FluxBottomNavItem(
                tab = FluxBottomTab.Create,
                label = stringResource(R.string.ds_bottom_nav_create),
                icon = FluxIcons.create,
                selected = selected == FluxBottomTab.Create,
                onClick = { onSelected(FluxBottomTab.Create) },
                modifier = Modifier.weight(1f),
            )
            FluxBottomNavItem(
                tab = FluxBottomTab.Me,
                label = stringResource(R.string.ds_bottom_nav_me),
                icon = FluxIcons.person,
                selected = selected == FluxBottomTab.Me,
                onClick = { onSelected(FluxBottomTab.Me) },
                showUnreadDot = hasUnreadOnMe,
                modifier = Modifier.weight(1f),
            )
        }
    }
}

@Composable
private fun FluxBottomNavItem(
    tab: FluxBottomTab,
    label: String,
    icon: ImageVector,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    showUnreadDot: Boolean = false,
) {
    val colors = FluxTheme.colors
    val interaction = remember { MutableInteractionSource() }
    val contentColor = if (selected) colors.accent else colors.secondary
    val description = if (tab == FluxBottomTab.Me && showUnreadDot) {
        stringResource(R.string.ds_bottom_nav_me_unread)
    } else {
        label
    }
    Column(
        modifier = modifier
            .fillMaxHeight()
            .selectable(
                selected = selected,
                interactionSource = interaction,
                indication = null,
                role = Role.Tab,
                onClick = onClick,
            )
            .semantics { contentDescription = description },
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Top,
    ) {
        Box(
            modifier = Modifier
                .padding(top = 0.dp)
                .size(width = 26.dp, height = 3.dp)
                .background(
                    if (selected) colors.accent else androidx.compose.ui.graphics.Color.Transparent,
                    FluxTheme.shapes.pill,
                ),
        )
        Box(modifier = Modifier.height(11.dp))
        Box {
            Icon(
                imageVector = icon,
                contentDescription = null,
                modifier = Modifier.size(22.dp),
                tint = contentColor,
            )
            if (showUnreadDot) {
                Box(
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(top = 0.dp)
                        .size(6.dp)
                        .background(colors.accent, FluxTheme.shapes.pill),
                )
            }
        }
        Box(modifier = Modifier.height(5.dp))
        Text(
            text = label,
            style = if (selected) FluxTheme.type.captionStrong else FluxTheme.type.caption,
            color = contentColor,
        )
    }
}
