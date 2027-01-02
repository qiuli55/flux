package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Build
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Remove
import androidx.compose.material.icons.outlined.Terminal
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

enum class AuiToolStatus { RUNNING, SUCCESS, ERROR, STOPPED }

/**
 * affectUI ToolCallCard 的 Compose 版。
 *
 * 一行式头部：工具图标、等宽名称、弱色摘要、状态（旋转 / 对勾 / 失败 + 用时）和展开箭头。
 * 点开才看参数与结果；运行中实时计时，结束时冻结为最终用时。失败默认展开。
 * 所有颜色来自 FluxTheme 令牌，动效只有旋转 / 透明度 / 位移，减少动态时全部静止。
 */
@Composable
fun AuiToolCallCard(
    title: String,
    modifier: Modifier = Modifier,
    summary: String = "",
    status: AuiToolStatus = AuiToolStatus.RUNNING,
    command: Boolean = false,
    args: String? = null,
    result: String? = null,
    error: String? = null,
    startedAtMs: Long = 0L,
    durationMs: Long? = null,
    defaultOpen: Boolean = false,
    open: Boolean? = null,
    onOpenChange: ((Boolean) -> Unit)? = null,
    openOnError: Boolean = true,
    retryLabel: String = "重试",
    onRetry: (() -> Unit)? = null,
    previewLines: List<String> = emptyList(),
    previewOverflow: String? = null,
    maxCodeHeight: Dp = 180.dp,
    headerModifier: Modifier = Modifier,
    bodyModifier: Modifier = Modifier,
    previewModifier: Modifier = Modifier,
    bodyFooter: (@Composable ColumnScope.() -> Unit)? = null,
    decodeLabels: Boolean = true,
) {
    var manual by rememberSaveable { mutableStateOf<Boolean?>(null) }
    var autoOpened by remember { mutableStateOf(false) }
    LaunchedEffect(status) {
        if (openOnError && open == null && status == AuiToolStatus.ERROR && manual == null) {
            autoOpened = true
        } else if (status != AuiToolStatus.ERROR) {
            autoOpened = false
        }
    }
    val expanded = open ?: manual ?: (autoOpened || defaultOpen)

    val liveMs = rememberAuiStopwatch(status == AuiToolStatus.RUNNING, startedAtMs)
    val shownMs = when (status) {
        AuiToolStatus.RUNNING -> liveMs ?: 0L
        AuiToolStatus.SUCCESS -> durationMs ?: liveMs
        else -> null
    }
    val statusText = when (status) {
        AuiToolStatus.RUNNING -> auiFormatDuration(shownMs ?: 0L, live = true)
        AuiToolStatus.SUCCESS -> shownMs?.let { auiFormatDuration(it, live = false) }
        AuiToolStatus.ERROR -> "失败"
        AuiToolStatus.STOPPED -> "已停止"
    }
    val reduceMotion = FluxTheme.reduceMotion
    val rotate = animateFloatAsState(
        targetValue = if (expanded) 180f else 0f,
        animationSpec = tween(if (reduceMotion) 0 else 220, easing = FluxTheme.motion.easeStandard),
        label = "aui-tool-chevron",
    )
    val shape = FluxTheme.shapes.r10
    val labelStyle = FluxTheme.type.micro.copy(letterSpacing = .5.sp)
    val nameStyle = auiMonoStyle(FluxTheme.type.caption, 12.sp)
    val bodyStyle = auiMonoStyle(FluxTheme.type.meta, 11.5.sp)

    Column(modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 40.dp)
                .clip(shape)
                .clickable(role = Role.Button) {
                    val next = !expanded
                    if (open == null) {
                        manual = next
                        autoOpened = false
                    }
                    onOpenChange?.invoke(next)
                }
                .semantics { stateDescription = if (expanded) "已展开" else "已收起" }
                .padding(horizontal = 2.dp)
                .then(headerModifier),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                imageVector = if (command) Icons.Outlined.Terminal else Icons.Outlined.Build,
                contentDescription = null,
                tint = FluxTheme.colors.muted,
                modifier = Modifier.size(14.dp),
            )
            Spacer(Modifier.width(7.dp))
            Row(Modifier.weight(1f), verticalAlignment = Alignment.CenterVertically) {
                AuiDecodedText(
                    text = title,
                    style = nameStyle,
                    color = auiInk(.86f),
                    durationMs = AUI_DECODE_DURATION_MS,
                    decode = decodeLabels,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                if (summary.isNotBlank()) {
                    Spacer(Modifier.width(6.dp))
                    AuiDecodedText(
                        text = summary,
                        style = FluxTheme.type.caption,
                        color = FluxTheme.colors.secondary,
                        durationMs = AUI_DECODE_DURATION_MS,
                        decode = decodeLabels,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                }
            }
            if (statusText != null) {
                Spacer(Modifier.width(6.dp))
                Box(
                    modifier = Modifier.widthIn(min = if (status == AuiToolStatus.ERROR) 0.dp else 36.dp),
                    contentAlignment = Alignment.CenterEnd,
                ) {
                    Text(
                        text = statusText,
                        style = auiMonoStyle(FluxTheme.type.micro, 10.5.sp),
                        color = if (status == AuiToolStatus.ERROR) {
                            FluxTheme.colors.error
                        } else {
                            FluxTheme.colors.muted
                        },
                        maxLines = 1,
                    )
                }
            }
            Spacer(Modifier.width(4.dp))
            Box(Modifier.size(14.dp), contentAlignment = Alignment.Center) {
                AuiToolStatusGlyph(status)
            }
            Icon(
                imageVector = Icons.Outlined.KeyboardArrowDown,
                contentDescription = null,
                tint = FluxTheme.colors.muted,
                modifier = Modifier
                    .size(14.dp)
                    .graphicsLayer { rotationZ = rotate.value },
            )
        }

        if (previewLines.isNotEmpty() || previewOverflow != null) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .then(previewModifier)
                    .padding(start = 21.dp, end = 18.dp, top = 1.dp, bottom = 2.dp),
                verticalArrangement = Arrangement.spacedBy(1.dp),
            ) {
                previewLines.forEach { line ->
                    Text(
                        text = line,
                        style = auiMonoStyle(FluxTheme.type.micro, 11.sp),
                        color = if (status == AuiToolStatus.RUNNING) auiInk(.50f) else auiInk(.38f),
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                if (previewOverflow != null) {
                    Text(
                        text = previewOverflow,
                        style = auiMonoStyle(FluxTheme.type.micro, 10.sp),
                        color = auiInk(.30f),
                        maxLines = 1,
                    )
                }
            }
        }

        AnimatedVisibility(
            visible = expanded,
            enter = fadeIn(tween(if (reduceMotion) 0 else 180, easing = FluxTheme.motion.easeEnter)),
            exit = fadeOut(tween(if (reduceMotion) 0 else 120, easing = FluxTheme.motion.easeExit)),
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .then(bodyModifier)
                    .padding(start = 21.dp, end = 2.dp, top = 4.dp, bottom = 6.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                if (status == AuiToolStatus.ERROR) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(FluxTheme.shapes.r8)
                            .background(FluxTheme.colors.errorBg)
                            .border(1.dp, FluxTheme.colors.error.copy(alpha = .18f), FluxTheme.shapes.r8)
                            .padding(start = 10.dp, top = 8.dp, end = 8.dp, bottom = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            Icons.Outlined.Close,
                            contentDescription = null,
                            tint = FluxTheme.colors.error,
                            modifier = Modifier.size(15.dp),
                        )
                        Spacer(Modifier.width(8.dp))
                        Text(
                            text = error?.takeIf { it.isNotBlank() } ?: "工具调用失败",
                            style = FluxTheme.type.caption,
                            color = FluxTheme.colors.error,
                            maxLines = 6,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                        if (onRetry != null) {
                            Spacer(Modifier.width(6.dp))
                            Row(
                                modifier = Modifier
                                    .clip(FluxTheme.shapes.r7)
                                    .clickable(role = Role.Button, onClick = onRetry)
                                    .padding(horizontal = 8.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Icon(
                                    Icons.Outlined.Refresh,
                                    contentDescription = null,
                                    tint = auiInk(.75f),
                                    modifier = Modifier.size(13.dp),
                                )
                                Spacer(Modifier.width(4.dp))
                                Text(retryLabel, style = FluxTheme.type.meta, color = auiInk(.82f))
                            }
                        }
                    }
                }
                if (args != null) {
                    CodeSection(label = "参数", text = args, style = bodyStyle, maxHeight = maxCodeHeight, labelStyle = labelStyle)
                }
                when {
                    result != null -> CodeSection(
                        label = "结果",
                        text = result,
                        style = bodyStyle,
                        maxHeight = maxCodeHeight,
                        labelStyle = labelStyle,
                    )
                    status == AuiToolStatus.RUNNING -> Text(
                        text = "等待结果…",
                        style = FluxTheme.type.caption,
                        color = FluxTheme.colors.muted,
                    )
                    args == null -> Text(
                        text = "没有参数或结果。",
                        style = FluxTheme.type.caption,
                        color = FluxTheme.colors.muted,
                    )
                }
                bodyFooter?.invoke(this)
            }
        }
    }
}

/**
 * 多条工具调用折叠成一行：`调用了 3 个工具`、失败数、总用时和展开箭头。
 * 组内卡片照常各自展示状态，组头只负责折叠与总计。
 */
@Composable
fun AuiToolCallGroup(
    title: String,
    expanded: Boolean,
    onExpandedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    running: Boolean = false,
    failedCount: Int = 0,
    durationLabel: String? = null,
    headerModifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val rotate = animateFloatAsState(
        targetValue = if (expanded) 180f else 0f,
        animationSpec = tween(if (reduceMotion) 0 else 220, easing = FluxTheme.motion.easeStandard),
        label = "aui-tool-group-chevron",
    )
    Column(modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 44.dp)
                .clip(FluxTheme.shapes.r8)
                .clickable(role = Role.Button) { onExpandedChange(!expanded) }
                .semantics { stateDescription = if (expanded) "已展开" else "已收起" }
                .padding(horizontal = 2.dp)
                .then(headerModifier),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                imageVector = Icons.Outlined.Build,
                contentDescription = null,
                tint = if (running) FluxTheme.colors.accent else FluxTheme.colors.muted,
                modifier = Modifier.size(14.dp),
            )
            Spacer(Modifier.width(7.dp))
            Text(
                text = title,
                style = FluxTheme.type.caption,
                color = auiInk(if (running) .72f else .56f),
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f, fill = false),
            )
            if (!running && failedCount > 0) {
                Spacer(Modifier.width(5.dp))
                Text(
                    text = "· $failedCount 失败",
                    style = FluxTheme.type.meta,
                    color = FluxTheme.colors.error,
                    maxLines = 1,
                )
            }
            if (durationLabel != null) {
                Spacer(Modifier.width(5.dp))
                Text(
                    text = durationLabel,
                    style = auiMonoStyle(FluxTheme.type.micro, 10.5.sp),
                    color = auiInk(.34f),
                    maxLines = 1,
                )
            }
            Icon(
                imageVector = Icons.Outlined.KeyboardArrowDown,
                contentDescription = null,
                tint = auiInk(.42f),
                modifier = Modifier
                    .size(14.dp)
                    .graphicsLayer { rotationZ = rotate.value },
            )
        }
        if (expanded) {
            Column(Modifier.fillMaxWidth(), content = content)
        }
    }
}

@Composable
private fun CodeSection(
    label: String,
    text: String,
    style: androidx.compose.ui.text.TextStyle,
    maxHeight: Dp,
    labelStyle: androidx.compose.ui.text.TextStyle,
) {
    Column(Modifier.fillMaxWidth()) {
        Text(text = label, style = labelStyle, color = FluxTheme.colors.muted)
        Spacer(Modifier.height(4.dp))
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(max = maxHeight)
                .clip(FluxTheme.shapes.r8)
                .background(FluxTheme.colors.subtle)
                .border(1.dp, FluxTheme.colors.line, FluxTheme.shapes.r8)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 9.dp, vertical = 7.dp),
        ) {
            Text(
                text = text,
                style = style,
                color = auiInk(.72f),
            )
        }
    }
}

/** 运行中旋转的细弧；成功对勾 / 失败叉 / 停止横线都占同一个 14dp 格子，状态切换不跳。 */
@Composable
private fun AuiToolStatusGlyph(status: AuiToolStatus) {
    when (status) {
        AuiToolStatus.RUNNING -> AuiToolSpinner()
        AuiToolStatus.SUCCESS -> Icon(
            Icons.Outlined.Check,
            contentDescription = null,
            tint = FluxTheme.colors.accent,
            modifier = Modifier.size(14.dp),
        )
        AuiToolStatus.ERROR -> Icon(
            Icons.Outlined.Close,
            contentDescription = null,
            tint = FluxTheme.colors.error,
            modifier = Modifier.size(13.dp),
        )
        AuiToolStatus.STOPPED -> Icon(
            Icons.Outlined.Remove,
            contentDescription = null,
            tint = FluxTheme.colors.muted,
            modifier = Modifier.size(12.dp),
        )
    }
}

@Composable
private fun AuiToolSpinner() {
    val reduceMotion = FluxTheme.reduceMotion
    val transition = rememberInfiniteTransition(label = "aui-tool-spinner")
    val angle by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(tween(900, easing = LinearEasing), RepeatMode.Restart),
        label = "aui-tool-angle",
    )
    val rotation = if (reduceMotion) 45f else angle
    val trackColor = FluxTheme.colors.line
    val accentColor = FluxTheme.colors.accent
    Canvas(
        Modifier
            .size(13.dp)
            .graphicsLayer { rotationZ = rotation },
    ) {
        val stroke = 1.5.dp.toPx()
        val inset = stroke / 2f
        drawArc(
            color = trackColor,
            startAngle = 0f,
            sweepAngle = 360f,
            useCenter = false,
            topLeft = Offset(inset, inset),
            size = androidx.compose.ui.geometry.Size(
                this.size.width - stroke,
                this.size.height - stroke,
            ),
            style = androidx.compose.ui.graphics.drawscope.Stroke(width = stroke),
        )
        drawArc(
            color = accentColor,
            startAngle = -90f,
            sweepAngle = 96f,
            useCenter = false,
            topLeft = Offset(inset, inset),
            size = androidx.compose.ui.geometry.Size(
                this.size.width - stroke,
                this.size.height - stroke,
            ),
            style = androidx.compose.ui.graphics.drawscope.Stroke(width = stroke, cap = StrokeCap.Round),
        )
    }
}
