package top.qiuli55.flux.mobile.core.designsystem.component.message

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButtonVariant
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxTextButton
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxContentCard
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxContentCardSize
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxRecognitionMark
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 6.10.1 时间分隔。 */
@Composable
fun FluxTimeDivider(text: String, modifier: Modifier = Modifier) {
    Box(modifier = modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        Text(text = text, style = FluxTheme.type.micro, color = FluxTheme.colors.muted)
    }
}

/** 6.10.2 用户消息里的附件条。 */
data class FluxMessageAttachment(val name: String, val size: String)

/** 6.10.2 用户消息气泡。 */
@Composable
fun FluxUserMessageBubble(
    text: String,
    modifier: Modifier = Modifier,
    attachments: List<FluxMessageAttachment> = emptyList(),
) {
    val colors = FluxTheme.colors
    Column(
        modifier = modifier
            .widthIn(max = 303.dp)
            .background(colors.accentBg, FluxTheme.shapes.r16)
            .padding(start = 16.dp, end = 16.dp, top = 18.dp, bottom = 14.dp)
            .semantics(mergeDescendants = true) { contentDescription = "你：$text" },
    ) {
        Text(text = text, style = FluxTheme.type.body, color = colors.ink)
        attachments.forEach { attachment ->
            Spacer(modifier = Modifier.height(10.dp))
            Row(
                modifier = Modifier
                    .heightIn(min = 22.dp)
                    .background(colors.surface, FluxTheme.shapes.r7)
                    .padding(horizontal = 8.dp, vertical = 3.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    imageVector = FluxIcons.file,
                    contentDescription = null,
                    modifier = Modifier.size(15.dp),
                    tint = colors.accent,
                )
                Spacer(modifier = Modifier.width(5.dp))
                Text(
                    text = "${attachment.name} · ${attachment.size}",
                    style = FluxTheme.type.micro,
                    color = colors.secondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

/** 6.10.3 回复（Agent 或助理）的说话人行与正文槽。 */
@Composable
fun FluxReplyBlock(
    speaker: String,
    modifier: Modifier = Modifier,
    status: String? = null,
    assistant: Boolean = false,
    content: @Composable ColumnScope.() -> Unit,
) {
    val colors = FluxTheme.colors
    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier.padding(horizontal = 20.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (assistant) {
                FluxRecognitionMark(size = 20.dp)
                Spacer(modifier = Modifier.width(9.dp))
            }
            Text(
                text = speaker,
                style = FluxTheme.type.captionStrong,
                color = colors.secondary,
                modifier = Modifier.weight(1f),
            )
            if (status != null) {
                Text(text = status, style = FluxTheme.type.meta, color = colors.muted)
            }
        }
        Spacer(modifier = Modifier.height(8.dp))
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp)
                .semantics(mergeDescendants = true) {
                    contentDescription = "$speaker："
                    if (status == "回复中…") stateDescription = "回复中"
                },
            content = content,
        )
    }
}

/** 6.10.4 流式光标。 */
@Composable
fun FluxStreamingCaret(modifier: Modifier = Modifier) {
    Box(
        modifier = modifier
            .size(width = 2.dp, height = 18.dp)
            .background(FluxTheme.colors.accent),
    )
}

/** 6.10.5 发送失败气泡与重试按钮。 */
@Composable
fun FluxFailedMessageBubble(
    text: String,
    status: String,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.End,
            verticalAlignment = Alignment.Top,
        ) {
            Icon(
                imageVector = FluxIcons.alert,
                contentDescription = null,
                modifier = Modifier.padding(top = 4.dp).size(20.dp),
                tint = FluxTheme.colors.error,
            )
            Spacer(modifier = Modifier.width(9.dp))
            Column(
                modifier = Modifier
                    .widthIn(max = 316.dp)
                    .background(FluxTheme.colors.accentBg, FluxTheme.shapes.r16)
                    .padding(start = 16.dp, end = 16.dp, top = 18.dp, bottom = 14.dp)
                    .semantics(mergeDescendants = true) {
                        contentDescription = "你：$text"
                        stateDescription = "未发送"
                    },
            ) {
                Text(text = text, style = FluxTheme.type.body, color = FluxTheme.colors.ink)
                Spacer(modifier = Modifier.height(10.dp))
                Text(text = status, style = FluxTheme.type.meta, color = FluxTheme.colors.error)
            }
        }
        Spacer(modifier = Modifier.height(12.dp))
        Box(modifier = Modifier.fillMaxWidth(), contentAlignment = Alignment.CenterEnd) {
            FluxButton(
                text = "重试这条消息",
                onClick = onRetry,
                variant = FluxButtonVariant.Secondary,
                icon = FluxIcons.refresh,
            )
        }
    }
}

/** 6.10.6 系统状态行。 */
@Composable
fun FluxSystemStatusLine(
    text: String,
    modifier: Modifier = Modifier,
    icon: androidx.compose.ui.graphics.vector.ImageVector = FluxIcons.info,
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .semantics(mergeDescendants = true) { contentDescription = text },
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            modifier = Modifier.size(14.dp),
            tint = FluxTheme.colors.muted,
        )
        Spacer(modifier = Modifier.width(5.dp))
        Text(text = text, style = FluxTheme.type.meta, color = FluxTheme.colors.muted)
    }
}

/** 6.10.7 前情摘要卡。 */
@Composable
fun FluxSummaryCard(
    title: String,
    body: String,
    expanded: Boolean,
    onToggleExpand: () -> Unit,
    modifier: Modifier = Modifier,
) {
    FluxContentCard(modifier = modifier, size = FluxContentCardSize.Small) {
        Text(text = title, style = FluxTheme.type.labelXs, color = FluxTheme.colors.ink)
        Spacer(modifier = Modifier.height(6.dp))
        Text(
            text = body,
            style = FluxTheme.type.bodyS,
            color = FluxTheme.colors.ink,
            maxLines = if (expanded) Int.MAX_VALUE else 4,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(modifier = Modifier.height(4.dp))
        FluxTextButton(text = if (expanded) "收起" else "展开", onClick = onToggleExpand)
    }
}
