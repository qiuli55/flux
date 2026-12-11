package top.qiuli55.flux.mobile.ui.v2

import androidx.annotation.DrawableRes
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.SmartToy
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.R
import top.qiuli55.flux.mobile.data.TaskContextUsage
import java.text.NumberFormat

/**
 * 输入栏右侧的小控件：Agent 官方图标、上下文占用环、模型线框立方体。
 *
 * 这些控件只改变输入栏的排列与入口，不改变对话页的整体信息架构；
 * 深浅色都从 [V2Colors] 取色，图标填充色由 values / values-night 资源切换。
 */

/** runtime → 官方图标资源；未知 runtime 返回 null，由调用方回落中性占位。 */
@DrawableRes
internal fun agentRuntimeIconRes(runtime: String): Int? = when (runtime.trim().lowercase()) {
    "claude-code", "claude_code", "claude" -> R.drawable.ic_agent_claude_code
    "codex" -> R.drawable.ic_agent_codex
    "opencode" -> R.drawable.ic_agent_opencode
    else -> null
}

/** Agent 官方图标（带圆角底），未知 runtime 用中性机器人图标，不伪造官方标。 */
@Composable
internal fun AgentRuntimeIcon(
    runtime: String,
    modifier: Modifier = Modifier,
    size: Dp = 20.dp,
) {
    val res = agentRuntimeIconRes(runtime)
    Box(
        modifier
            .size(size)
            .clip(RoundedCornerShape(size * .28f))
            .background(V2Colors.ink(.06f)),
        contentAlignment = Alignment.Center,
    ) {
        if (res != null) {
            Image(
                painter = painterResource(res),
                contentDescription = null,
                modifier = Modifier.size(size * .72f),
            )
        } else {
            Icon(
                Icons.Outlined.SmartToy,
                contentDescription = null,
                tint = V2Colors.ink(.52f),
                modifier = Modifier.size(size * .62f),
            )
        }
    }
}

/**
 * Agent 触发器：只画官方运行时图标，不再显示 Agent 名称。
 *
 * 视觉尺寸向旁边的权限盾牌靠拢（外 48dp 触摸目标 / 内 32dp 圆钮）；
 * 名称放在 contentDescription 和点开后的下拉菜单里，避免名字后拖出一长截空尾。
 */
@Composable
internal fun AgentPill(
    agent: V2Agent,
    pendingAgentLabel: String?,
    enabled: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    size: Dp = 48.dp,
) {
    Box(
        modifier
            .size(size)
            .testTag(V2ComposerTags.AGENT_BUTTON)
            .clip(CircleShape)
            .clickable(enabled = enabled, onClick = onClick)
            .semantics {
                contentDescription = buildString {
                    append("切换 Agent：${agent.name}")
                    if (pendingAgentLabel != null) append("，本轮结束后切换到 $pendingAgentLabel")
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        Box(
            Modifier
                .size(32.dp)
                .clip(CircleShape)
                .background(V2Colors.ink(.05f)),
            contentAlignment = Alignment.Center,
        ) {
            AgentRuntimeIcon(
                runtime = agent.runtime,
                modifier = Modifier.testTag(V2ComposerTags.AGENT_ICON),
                size = 18.dp,
            )
        }
    }
}

/** 上下文占用环：灰色底环 + 蓝色占用弧（警告/将满时换琥珀/玫红）。 */
@Composable
internal fun ContextRingButton(
    usage: TaskContextUsage,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    diameter: Dp = 44.dp,
) {
    val percent = (usage.window?.let { it.percent ?: 0 } ?: usage.percent).coerceIn(0, 100)
    val arcPercent = animateFloatAsState(percent.toFloat(), tween(250), label = "context-ring")
    val arcColor = contextRingColor(usage)
    Box(
        modifier
            .testTag(V2ComposerTags.CONTEXT_RING)
            .size(diameter)
            .clip(CircleShape)
            .clickable(onClick = onClick)
            .semantics {
                contentDescription = if (usage.window?.source == "runtime" && usage.window.percent == null) {
                    "等待上下文用量"
                } else if (usage.window?.unit == "characters") {
                    "指令字符预算 $percent%"
                } else {
                    "上下文占用 $percent%"
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        Canvas(Modifier.size(22.dp)) {
            val stroke = 2.6.dp.toPx()
            val topLeft = Offset(stroke / 2f, stroke / 2f)
            val arcSize = Size(size.width - stroke, size.height - stroke)
            drawArc(
                color = V2Colors.ringTrack,
                startAngle = 0f,
                sweepAngle = 360f,
                useCenter = false,
                topLeft = topLeft,
                size = arcSize,
                style = Stroke(width = stroke, cap = StrokeCap.Round),
            )
            val sweep = 360f * (arcPercent.value / 100f)
            if (sweep > 0f) {
                drawArc(
                    color = arcColor,
                    startAngle = -90f,
                    sweepAngle = sweep,
                    useCenter = false,
                    topLeft = topLeft,
                    size = arcSize,
                    style = Stroke(width = stroke, cap = StrokeCap.Round),
                )
            }
        }
    }
}

internal fun contextRingColor(usage: TaskContextUsage): Color = when {
    usage.window?.unit == "characters" -> V2Colors.ink(.48f)
    else -> when (usage.window?.level ?: usage.level) {
        "full" -> V2Colors.rose
        "warning" -> V2Colors.amber
        else -> V2Colors.blue
    }
}

/** 点环後展开的占用详情文案：等级提示 + 具体数字，不丢信息。 */
internal fun contextUsageHint(level: String): String = when (level) {
    "full" -> "下一轮内容已达到发送预算。可以新建对话并带上摘要。"
    "warning" -> "下一轮内容接近发送预算。可以新建对话并带上摘要。"
    else -> "下一轮还有发送余量。"
}

/** 平台分配的是发送字符预算，历史条数单独展示。 */
@Composable
internal fun ContextInfoContent(usage: TaskContextUsage, modifier: Modifier = Modifier) {
    val window = usage.window
    val runtime = window?.source == "runtime"
    val percent = (if (runtime) window?.percent else usage.percent)?.coerceIn(0, 100)
    val numbers = remember { NumberFormat.getIntegerInstance() }
    val usedValue = if (runtime) window?.usedTokens else usage.usedChars.coerceAtLeast(0).toLong()
    val budget = if (runtime) window?.budgetTokens else usage.budgetChars.toLong()
    val unit = if (runtime) "tokens" else "字符"
    val level = if (runtime) window?.level else usage.level
    Column(
        modifier.width(262.dp).testTag(V2ComposerTags.CONTEXT_INFO)
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Label(if (runtime) "会话上下文" else "下一轮指令预算", 14f, V2Colors.ink(.88f), weight = FontWeight.Medium)
            Spacer(Modifier.weight(1f))
            if (percent != null && budget != null && budget > 0) {
                Label("$percent%", 18f, contextRingColor(usage), FontWeight.SemiBold, mono = true)
            }
        }
        if (percent != null && budget != null && budget > 0 && usedValue != null) {
            Box(
                Modifier.fillMaxWidth().height(4.dp).clip(RoundedCornerShape(2.dp))
                    .background(V2Colors.ringTrack),
            ) {
                if (percent > 0) {
                    Box(Modifier.fillMaxWidth(percent / 100f).height(4.dp).background(contextRingColor(usage)))
                }
            }
            val title = if (runtime) "运行时读数" else "指令预算"
            Label("$title · ${numbers.format(usedValue)} / ${numbers.format(budget)} $unit", 12f, V2Colors.ink(.73f))
            val over = usedValue - budget
            if (over > 0) {
                Label("超出预算 ${numbers.format(over)} $unit", 11f, V2Colors.rose)
            }
        } else if (runtime) {
            Label("等待用量或模型预算", 12f, V2Colors.ink(.57f))
        }
        window?.compaction?.let { compaction ->
            val message = when (compaction.status) {
                "running" -> "整理上下文中"
                "awaiting_usage" -> "已整理，等待读数"
                "failed" -> "上下文整理失败，保留上次读数"
                "completed" -> "整理前 ${compaction.beforeTokens ?: "—"} → 整理后 ${compaction.afterTokens ?: "—"} tokens"
                else -> ""
            }
            if (message.isNotEmpty()) Label(message, 11f, V2Colors.ink(.57f))
        }
        val count = usage.messageCount.coerceAtLeast(usage.usedMessages).coerceAtLeast(0)
        Label("可参考的历史 · ${numbers.format(count)} 条", 12f, V2Colors.ink(.73f))
        if (!runtime && usage.instructionChars > 0) {
            Label("占用按组装后的指令、摘要和工作记忆计算。", 11f, V2Colors.ink(.57f))
        }
        if (level == "full" || level == "warning") {
            Label(contextUsageHint(level), 11f, contextRingColor(usage))
        }
    }
}

/** 模型选择入口：线框立方体，与上下文环并排放在输入栏右侧。 */
@Composable
internal fun ModelCubeButton(
    enabled: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    diameter: Dp = 44.dp,
) {
    val tint = if (enabled) V2Colors.ink(.62f) else V2Colors.ink(.20f)
    Box(
        modifier
            .testTag(V2ComposerTags.MODEL_BUTTON)
            .size(diameter)
            .clip(CircleShape)
            .clickable(enabled = enabled, onClick = onClick)
            .semantics { contentDescription = "切换模型" },
        contentAlignment = Alignment.Center,
    ) {
        Canvas(Modifier.size(21.dp)) {
            val stroke = 1.5.dp.toPx()
            val w = size.width
            val h = size.height
            val top = Offset(w * .50f, h * .06f)
            val upperLeft = Offset(w * .08f, h * .30f)
            val upperRight = Offset(w * .92f, h * .30f)
            val lowerLeft = Offset(w * .08f, h * .72f)
            val lowerRight = Offset(w * .92f, h * .72f)
            val bottom = Offset(w * .50f, h * .96f)
            val center = Offset(w * .50f, h * .50f)
            val outline = Path().apply {
                moveTo(top.x, top.y)
                lineTo(upperRight.x, upperRight.y)
                lineTo(lowerRight.x, lowerRight.y)
                lineTo(bottom.x, bottom.y)
                lineTo(lowerLeft.x, lowerLeft.y)
                lineTo(upperLeft.x, upperLeft.y)
                close()
            }
            drawPath(outline, color = tint, style = Stroke(width = stroke, join = StrokeJoin.Round))
            // 顶部立方体的三条内棱，形成线框立方体而不是普通六边形。
            drawLine(tint, top, center, strokeWidth = stroke, cap = StrokeCap.Round)
            drawLine(tint, upperLeft, center, strokeWidth = stroke, cap = StrokeCap.Round)
            drawLine(tint, upperRight, center, strokeWidth = stroke, cap = StrokeCap.Round)
        }
    }
}
