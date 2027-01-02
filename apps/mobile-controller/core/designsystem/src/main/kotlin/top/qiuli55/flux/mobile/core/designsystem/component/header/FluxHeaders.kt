package top.qiuli55.flux.mobile.core.designsystem.component.header

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.R
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxIconButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxIconButtonVariant
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxRecognitionMark
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 6.4.1 一级页页头：随内容滚动，不吸顶。 */
@Composable
fun FluxRootHeader(
    title: String,
    subtitle: String,
    actionIcon: ImageVector,
    onAction: () -> Unit,
    actionDescription: String,
    modifier: Modifier = Modifier,
    horizontalPadding: Dp = 20.dp,
    compact: Boolean = false,
) {
    val colors = FluxTheme.colors
    Column(modifier = modifier.fillMaxWidth().padding(horizontal = horizontalPadding)) {
        Spacer(modifier = Modifier.height(if (compact) 8.dp else 16.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            FluxRecognitionMark(size = 22.dp)
            Spacer(modifier = Modifier.width(8.dp))
            if (compact) {
                Text(
                    text = title,
                    style = FluxTheme.type.serifHeadlineS,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f).semantics { heading() },
                )
            } else {
                Text(text = "Flux", style = FluxTheme.type.label, color = colors.ink)
                Spacer(modifier = Modifier.weight(1f))
            }
            FluxIconButton(
                icon = actionIcon,
                contentDescription = actionDescription,
                onClick = onAction,
                variant = FluxIconButtonVariant.Accent,
            )
        }
        if (compact) {
            Spacer(modifier = Modifier.height(10.dp))
            return@Column
        }
        Spacer(modifier = Modifier.height(14.dp))
        Text(
            text = title,
            style = FluxTheme.type.serifDisplay,
            color = colors.ink,
            modifier = Modifier.semantics { heading() },
        )
        Spacer(modifier = Modifier.height(2.dp))
        Text(
            text = subtitle,
            style = FluxTheme.type.caption,
            color = colors.secondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(modifier = Modifier.height(12.dp))
    }
}

/** 6.4.2 二级页页头：固定，底部 1 dp 分隔线。 */
@Composable
fun FluxDetailHeader(
    title: String,
    modifier: Modifier = Modifier,
    subtitle: String? = null,
    onBack: (() -> Unit)? = null,
    action: (@Composable () -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 12.dp, end = 12.dp, top = 12.dp, bottom = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (onBack != null) {
                FluxIconButton(
                    icon = top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons.back,
                    contentDescription = stringResource(R.string.ds_back),
                    onClick = onBack,
                    variant = FluxIconButtonVariant.Surface,
                )
                Spacer(modifier = Modifier.width(14.dp))
            }
            Column(
                modifier = Modifier
                    .weight(1f)
                    .semantics(mergeDescendants = true) { heading() },
            ) {
                Text(
                    text = title,
                    style = FluxTheme.type.titleL,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                if (!subtitle.isNullOrBlank()) {
                    Spacer(modifier = Modifier.height(2.dp))
                    Text(
                        text = subtitle,
                        style = FluxTheme.type.caption,
                        color = colors.secondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
            if (action != null) {
                Spacer(modifier = Modifier.width(8.dp))
                action()
            }
        }
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .height(1.dp)
                .background(colors.line),
        )
    }
}

/** 6.4.3 对话页头的三种变体。 */
enum class FluxChatHeaderVariant { Normal, Assistant, Project }

@Composable
fun FluxChatHeader(
    title: String,
    subtitle: String,
    variant: FluxChatHeaderVariant,
    onBack: (() -> Unit)? = null,
    onMore: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
    trailing: (@Composable () -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(start = 12.dp, end = 12.dp, top = 11.dp, bottom = 11.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (onBack != null) {
            FluxIconButton(
                icon = top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons.back,
                contentDescription = stringResource(R.string.ds_back),
                onClick = onBack,
                variant = FluxIconButtonVariant.Surface,
            )
            Spacer(modifier = Modifier.width(14.dp))
        }
        Column(
            modifier = Modifier
                .weight(1f)
                .semantics(mergeDescendants = true) {
                    heading()
                    contentDescription = "$title，$subtitle"
                },
        ) {
            Text(
                text = title,
                style = when (variant) {
                    FluxChatHeaderVariant.Normal, FluxChatHeaderVariant.Project -> FluxTheme.type.titleM
                    FluxChatHeaderVariant.Assistant -> FluxTheme.type.titleL
                },
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(modifier = Modifier.height(2.dp))
            Text(
                text = subtitle,
                style = FluxTheme.type.meta,
                color = colors.secondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        when {
            trailing != null -> trailing()
            onMore != null -> FluxIconButton(
                icon = top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons.more,
                contentDescription = stringResource(R.string.ds_more),
                onClick = onMore,
                variant = FluxIconButtonVariant.Surface,
            )
        }
    }
}

/** 6.4.4 认证页头：整页可滚动，没有固定页头。 */
@Composable
fun FluxAuthHeader(
    title: String,
    description: String,
    eyebrow: String,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    Column(modifier = modifier.fillMaxWidth().padding(horizontal = 20.dp)) {
        if (onBack != null) {
            FluxIconButton(
                icon = top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons.back,
                contentDescription = stringResource(R.string.ds_back),
                onClick = onBack,
                variant = FluxIconButtonVariant.Surface,
            )
        }
        Spacer(modifier = Modifier.height(40.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            FluxRecognitionMark(size = 35.dp)
            Spacer(modifier = Modifier.width(13.dp))
            Text(
                text = "Flux",
                fontSize = 25.sp,
                fontWeight = androidx.compose.ui.text.font.FontWeight.Bold,
                color = colors.ink,
            )
        }
        Spacer(modifier = Modifier.height(22.dp))
        Text(text = eyebrow, style = FluxTheme.type.metaStrong, color = colors.accent)
        Spacer(modifier = Modifier.height(14.dp))
        Text(
            text = title,
            style = FluxTheme.type.serifDisplay,
            color = colors.ink,
            modifier = Modifier.semantics { heading() },
        )
        Spacer(modifier = Modifier.height(10.dp))
        Text(text = description, style = FluxTheme.type.caption, color = colors.secondary)
        Spacer(modifier = Modifier.height(16.dp))
    }
}
