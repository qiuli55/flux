package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.ThumbDown
import androidx.compose.material.icons.outlined.ThumbUp
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

enum class AuiMessageAction { COPY, REGENERATE, FEEDBACK_UP, FEEDBACK_DOWN }

/**
 * affectUI MessageActions 的 Compose 版：回复下方一排低对比度图标按钮。
 *
 * 复制后图标短暂变成对勾；重新生成时箭头转一圈；赞/踩是本地选中态，再点一次取消。
 * 每个按钮保留 40dp 触摸区，视觉上只有 15dp 图标，安静地贴在消息末尾。
 */
@Composable
fun AuiMessageActions(
    text: String = "",
    modifier: Modifier = Modifier,
    actions: List<AuiMessageAction> = listOf(
        AuiMessageAction.COPY,
        AuiMessageAction.REGENERATE,
        AuiMessageAction.FEEDBACK_UP,
        AuiMessageAction.FEEDBACK_DOWN,
    ),
    regenerating: Boolean = false,
    onCopy: ((String) -> Unit)? = null,
    onRegenerate: (() -> Unit)? = null,
    onFeedback: ((Boolean?) -> Unit)? = null,
) {
    val clipboard = LocalClipboardManager.current
    var copied by remember { mutableStateOf(false) }
    var vote by remember { mutableStateOf<Boolean?>(null) }
    LaunchedEffect(copied) {
        if (copied) {
            delay(1_400L)
            copied = false
        }
    }
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        actions.forEach { action ->
            when (action) {
                AuiMessageAction.COPY -> ActionIcon(
                    description = if (copied) "已复制" else "复制",
                    onClick = {
                        clipboard.setText(AnnotatedString(text))
                        copied = true
                        onCopy?.invoke(text)
                    },
                ) {
                    if (copied) {
                        Icon(
                            Icons.Outlined.Check,
                            contentDescription = null,
                            tint = FluxTheme.colors.accent,
                            modifier = Modifier.size(15.dp),
                        )
                    } else {
                        Icon(
                            Icons.Outlined.ContentCopy,
                            contentDescription = null,
                            tint = FluxTheme.colors.muted,
                            modifier = Modifier.size(15.dp),
                        )
                    }
                }
                AuiMessageAction.REGENERATE -> ActionIcon(
                    description = "重新生成",
                    onClick = { onRegenerate?.invoke() },
                ) {
                    if (regenerating) {
                        SpinningRefresh()
                    } else {
                        Icon(
                            Icons.Outlined.Refresh,
                            contentDescription = null,
                            tint = FluxTheme.colors.muted,
                            modifier = Modifier.size(15.dp),
                        )
                    }
                }
                AuiMessageAction.FEEDBACK_UP -> ActionIcon(
                    description = "有帮助",
                    onClick = {
                        val next = if (vote == true) null else true
                        vote = next
                        onFeedback?.invoke(next)
                    },
                ) {
                    Icon(
                        Icons.Outlined.ThumbUp,
                        contentDescription = null,
                        tint = if (vote == true) FluxTheme.colors.accent else FluxTheme.colors.muted,
                        modifier = Modifier.size(15.dp),
                    )
                }
                AuiMessageAction.FEEDBACK_DOWN -> ActionIcon(
                    description = "没帮助",
                    onClick = {
                        val next = if (vote == false) null else false
                        vote = next
                        onFeedback?.invoke(next)
                    },
                ) {
                    Icon(
                        Icons.Outlined.ThumbDown,
                        contentDescription = null,
                        tint = if (vote == false) FluxTheme.colors.accent else FluxTheme.colors.muted,
                        modifier = Modifier.size(15.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun ActionIcon(
    description: String,
    onClick: () -> Unit,
    icon: @Composable () -> Unit,
) {
    Box(
        modifier = Modifier
            .size(40.dp)
            .clip(FluxTheme.shapes.pill)
            .semantics { contentDescription = description }
            .clickable(role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        icon()
    }
}

@Composable
private fun SpinningRefresh() {
    val reduceMotion = FluxTheme.reduceMotion
    val rotation: Float
    if (reduceMotion) {
        rotation = 0f
    } else {
        val transition = rememberInfiniteTransition(label = "aui-message-regenerate")
        val angle by transition.animateFloat(
            initialValue = 0f,
            targetValue = 360f,
            animationSpec = infiniteRepeatable(tween(900, easing = LinearEasing), RepeatMode.Restart),
            label = "aui-message-regenerate-angle",
        )
        rotation = angle
    }
    Icon(
        Icons.Outlined.Refresh,
        contentDescription = null,
        tint = FluxTheme.colors.muted,
        modifier = Modifier
            .size(15.dp)
            .graphicsLayer { rotationZ = rotation },
    )
}
