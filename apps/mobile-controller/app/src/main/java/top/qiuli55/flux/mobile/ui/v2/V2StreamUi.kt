package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.material.icons.outlined.ArrowDownward
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.ui.aui.AuiDecodedText
import top.qiuli55.flux.mobile.ui.aui.AuiNumberTicker
import top.qiuli55.flux.mobile.ui.aui.AuiShimmerText
import top.qiuli55.flux.mobile.ui.aui.AuiSkeleton
import top.qiuli55.flux.mobile.ui.aui.AuiThinkingLoader
import top.qiuli55.flux.mobile.ui.aui.AuiThinkingSize
import top.qiuli55.flux.mobile.ui.aui.AuiThinkingVariant
import top.qiuli55.flux.mobile.ui.aui.AuiToolCallCard
import top.qiuli55.flux.mobile.ui.aui.AuiToolCallGroup
import top.qiuli55.flux.mobile.ui.aui.AuiToolStatus

/** 实时流日志 tag：抓 logcat 时按 FluxStream 过滤连接/重连/去重事件。 */
internal const val FLUX_STREAM_LOG_TAG = "FluxStream"

/** 流式交互的测试 tag（Compose 测试与后续回归都靠它定位）。 */
internal object V2StreamTags {
    const val STATUS_FOOTER = "v2_stream_status_footer"
    const val REASONING = "v2_stream_reasoning"
    const val REASONING_BODY = "v2_stream_reasoning_body"
    const val REASONING_FULL = "v2_stream_reasoning_full"
    const val STATUS = "v2_stream_status"
    const val RETRY = "v2_stream_retry"
    const val ERROR = "v2_stream_error"
    const val JUMP_TO_BOTTOM = "v2_stream_jump_bottom"

    /** 输入框上方的 Codex 式状态行：Working… + 耗时 + 停止。 */
    const val WORKING_BAR = "v2_stream_working_bar"
    const val WORKING_LABEL = "v2_stream_working_label"
    const val WORKING_ELAPSED = "v2_stream_working_elapsed"
    const val WORKING_STOP = "v2_stream_working_stop"

    fun activity(id: String): String = "v2_stream_activity_$id"
    fun text(id: String): String = "v2_stream_text_$id"
    fun row(id: String): String = "v2_stream_row_$id"
    const val TIMELINE = "v2_stream_timeline"
    const val TIMELINE_SPINE = "v2_stream_timeline_spine"
    const val TIMELINE_SKELETON = "v2_stream_timeline_skeleton"

    fun group(id: String): String = "v2_stream_group_$id"
    fun groupToggle(id: String): String = "v2_stream_group_toggle_$id"
    fun tool(id: String): String = "v2_stream_tool_$id"
    fun toolBody(id: String): String = "v2_stream_tool_body_$id"
    fun toolStatus(id: String): String = "v2_stream_tool_status_$id"
    fun toolOutputTail(id: String): String = "v2_stream_tool_tail_$id"
}

/**
 * 输入区「停止」防抖：两次点击间隔小于 [windowMs] 时只认第一次。
 *
 * UI 有按钮防抖，ViewModel 还有一层同步状态抢占，双保险保证不会发出两个取消请求。
 * 纯逻辑，JVM 单测可直接覆盖。
 */
internal class StopTapGuard(private val windowMs: Long = 700L) {
    private var lastAcceptedMs: Long? = null

    fun tryAccept(nowMs: Long): Boolean {
        val last = lastAcceptedMs
        if (last != null && nowMs >= last && nowMs - last < windowMs) return false
        lastAcceptedMs = nowMs
        return true
    }
}

/**
 * 终态时间线的最后一段正文是不是就是落库消息里的那段最终答复。
 *
 * 落库正文是完整内容，流式单段正文有 [STREAM_TEXT_LIMIT] 上限，长回答只剩尾部；
 * 两种情况都视为「已经由时间线画过」，调用方应该只保留落库那一份，避免同一段话出现两遍。
 */
internal fun streamAnswerMatchesPersisted(streamText: String, persistedText: String): Boolean {
    val live = streamText.trim()
    val persisted = persistedText.trim()
    if (live.isEmpty() || persisted.isEmpty()) return false
    if (live == persisted) return true
    return live.length >= STREAM_TEXT_LIMIT && persisted.endsWith(live)
}

internal data class StreamTurnOutput(
    val process: StreamUiSnapshot,
    val answer: StreamTextStage?,
) {
    fun persistedReply(messages: List<V2Message>): V2Message? {
        if (!process.hasActivity && answer == null) return null
        val replies = messages.asReversed()
            .takeWhile { it.role != V2MessageRole.USER }
            .filter { it.role == V2MessageRole.AGENT && (it.kind == "text" || it.kind == "run_finished") }
        if (process.resultMessageId.isNotBlank()) {
            return replies.firstOrNull { it.id == process.resultMessageId }
        }
        if (process.runId.isNotBlank()) {
            return replies.firstOrNull { it.runId == process.runId }
        }
        if (process.liveActive || answer == null) return null
        return replies.firstOrNull()?.takeIf {
            streamAnswerMatchesPersisted(answer.text, it.text) || legacyAnswer(it.text) != it.text
        }
    }

    /** 旧服务端把过程和答复一起落库，并会裁掉增量边界的空白。 */
    fun legacyAnswer(persisted: String): String {
        if (answer?.phase != StreamTextPhase.UNSPECIFIED) return persisted
        val progress = process.textStages.joinToString("") { stage -> stage.text.filterNot(Char::isWhitespace) }
        if (progress.isEmpty()) return persisted
        var end = 0
        for (character in progress) {
            while (end < persisted.length && persisted[end].isWhitespace()) end++
            if (persisted.getOrNull(end++) != character) return persisted
        }
        val rest = persisted.substring(end).trim()
        val saved = rest.filterNot(Char::isWhitespace)
        val streamed = answer.text.filterNot(Char::isWhitespace)
        val matches = saved == streamed || (answer.text.length >= STREAM_TEXT_LIMIT && saved.endsWith(streamed))
        return if (matches) rest else persisted
    }
}

internal fun StreamUiSnapshot.turnOutput(): StreamTurnOutput {
    val text = textStages.filter { it.text.isNotBlank() }
    val answer = text.lastOrNull { it.phase == StreamTextPhase.FINAL_ANSWER }
        ?: text.lastOrNull { it.phase == StreamTextPhase.PARTIAL_ANSWER }
        ?: text.lastOrNull()?.takeIf {
            it.phase == StreamTextPhase.UNSPECIFIED &&
                !liveActive && (it == stages.lastOrNull() || resultMessageId.isNotBlank())
        }
    return StreamTurnOutput(copy(stages = stages.filter { it.id != answer?.id }), answer)
}

/** 时间线里的一行：就是一个阶段（思考 / 正文 / 命令组 / 工具组），按到达顺序排成连续工作流。 */
internal data class StreamTimelineRow(val stage: StreamStage) {
    val id: String get() = stage.id
}

/** 每个阶段一行：思考、正文、命令组不再被折叠成「执行过程」消息块。 */
internal fun List<StreamStage>.timelineRows(): List<StreamTimelineRow> =
    filterNot { it is StreamTextStage && it.text.isBlank() }
        .map { StreamTimelineRow(it) }

/** 行序错峰入场：约 35ms/行，封顶 240ms。纯函数，JVM 单测直接覆盖。 */
internal fun streamRowEnterDelayMs(index: Int): Int =
    (index.coerceAtLeast(0) * STREAM_ROW_STAGGER_MS).coerceAtMost(STREAM_ROW_STAGGER_CAP_MS)

private const val STREAM_ROW_STAGGER_MS = 35
private const val STREAM_ROW_STAGGER_CAP_MS = 240
private const val STREAM_ROW_ENTER_MS = 260
private const val STREAM_SPINE_DRAW_MS = 800

private val TimelineGutter = 18.dp
private val TimelineSpineX = 8.dp

/**
 * 本轮工作流：思考 / 正文 / 命令全部在同一条时间线里，行间距很小，
 * 视觉上是一个连续过程而不是若干消息块。
 *
 * 左侧虚线脊柱随内容自上而下绘制（约 800ms 线性），行内状态点/环压在脊柱上；
 * 每行首次出现带 translateY(6px) + opacity 从 0→1 的错峰入场，只动 transform / opacity。
 */
@Composable
internal fun StreamTimeline(
    rows: List<StreamTimelineRow>,
    errorLines: List<StreamErrorLine>,
    currentStageId: String?,
    modifier: Modifier = Modifier,
    onOpenUrl: (String) -> Unit = {},
    onSend: (String) -> Unit = {},
    onInspect: () -> Unit = {},
    loading: Boolean = true,
    /** 本轮是否还在执行：结束后过程行自动折叠成摘要（TRAE 式节点自动折叠）。 */
    live: Boolean = true,
    foldCompleted: Boolean = true,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val spineColor = FluxTheme.colors.edge.copy(alpha = .42f)
    val spine = remember { Animatable(if (reduceMotion) 1f else 0f) }
    LaunchedEffect(rows.isNotEmpty(), reduceMotion) {
        if (reduceMotion) {
            spine.snapTo(1f)
        } else if (rows.isNotEmpty() && spine.value < 1f) {
            spine.animateTo(1f, tween(STREAM_SPINE_DRAW_MS, easing = LinearEasing))
        }
    }
    var manualOpen by remember { mutableStateOf<Boolean?>(null) }
    LaunchedEffect(live) { if (live) manualOpen = null }
    val collapsible = foldCompleted && !live && rows.size > 2
    val folded = collapsible && manualOpen != true
    Column(
        modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        if (collapsible) {
            StreamFoldSummary(steps = rows.size, open = !folded, onToggle = { manualOpen = folded })
        }
        if (folded) {
            // 折叠态只留摘要行，过程行不再渲染；错误行始终可见。
        } else if (rows.isNotEmpty()) {
            Box(
                Modifier
                    .fillMaxWidth()
                    .testTag(V2StreamTags.TIMELINE),
            ) {
                Canvas(
                    Modifier
                        .matchParentSize()
                        .testTag(V2StreamTags.TIMELINE_SPINE),
                ) {
                    val progress = if (reduceMotion) 1f else spine.value
                    if (progress <= 0f) return@Canvas
                    val endY = size.height * progress
                    if (endY <= .5f) return@Canvas
                    val x = TimelineSpineX.toPx()
                    drawLine(
                        color = spineColor,
                        start = Offset(x, 0f),
                        end = Offset(x, endY),
                        strokeWidth = 2.dp.toPx(),
                        cap = StrokeCap.Round,
                        pathEffect = PathEffect.dashPathEffect(
                            intervals = floatArrayOf(3.dp.toPx(), 4.dp.toPx()),
                        ),
                    )
                }
                Column(
                    Modifier.fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    rows.forEachIndexed { index, row ->
                        key(row.id) {
                            StreamTimelineRowItem(
                                row = row,
                                index = index,
                                streaming = row.id == currentStageId,
                                onOpenUrl = onOpenUrl,
                                onSend = onSend,
                                onInspect = onInspect,
                            )
                        }
                    }
                }
            }
        } else if (loading && errorLines.isEmpty()) {
            StreamTimelineSkeleton()
        }
        errorLines.forEach { line -> StreamErrorRow(line) }
    }
}

/** 本轮结束后的过程摘要：✓ 执行过程 · N 步，点击展开/收起。 */
@Composable
private fun StreamFoldSummary(steps: Int, open: Boolean, onToggle: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(8.dp))
            .clickable(role = Role.Button, onClick = onToggle)
            .padding(vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Label("✓", 12f, V2Colors.ink(.50f))
        Spacer(Modifier.width(6.dp))
        Label("执行过程 · $steps 步", 12f, V2Colors.ink(.55f))
        Spacer(Modifier.weight(1f))
        Label(if (open) "收起 ⌃" else "展开 ⌄", 11f, V2Colors.ink(.45f))
    }
}

@Composable
private fun StreamTimelineRowItem(
    row: StreamTimelineRow,
    index: Int,
    streaming: Boolean,
    onOpenUrl: (String) -> Unit,
    onSend: (String) -> Unit,
    onInspect: () -> Unit,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val enterEasing = FluxTheme.motion.easeEnter
    val enter = remember { Animatable(if (reduceMotion) 1f else 0f) }
    LaunchedEffect(reduceMotion) {
        if (reduceMotion) {
            enter.snapTo(1f)
        } else if (enter.value < 1f) {
            val delayMs = streamRowEnterDelayMs(index)
            if (delayMs > 0) delay(delayMs.toLong())
            enter.animateTo(1f, tween(STREAM_ROW_ENTER_MS, easing = enterEasing))
        }
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.row(row.id))
            .graphicsLayer {
                alpha = enter.value
                translationY = (1f - enter.value) * 6.dp.toPx()
            },
    ) {
        Box(
            Modifier
                .width(TimelineGutter)
                .padding(top = 3.dp),
            contentAlignment = Alignment.TopCenter,
        ) {
            TimelineNode(row.stage, streaming)
        }
        Box(
            Modifier
                .weight(1f)
                .padding(start = 2.dp),
        ) {
            StreamStageContent(
                row.stage,
                streaming = streaming,
                onOpenUrl = onOpenUrl,
                onSend = onSend,
                onInspect = onInspect,
            )
        }
    }
}

/** 行内状态点/环：压在脊柱上，尺寸固定 12dp，状态切换只换颜色不跳大小。 */
@Composable
private fun TimelineNode(stage: StreamStage, streaming: Boolean) {
    val colors = FluxTheme.colors
    val active = when (stage) {
        is StreamThoughtStage -> stage.active
        is StreamToolGroupStage -> stage.running
        is StreamTextStage -> streaming
    }
    val failed = stage is StreamToolGroupStage &&
        stage.steps.any { it.status == StreamToolStatus.FAILED }
    val color = when {
        failed -> colors.error
        active -> colors.accent
        else -> colors.muted
    }
    Canvas(Modifier.size(12.dp)) {
        val center = Offset(size.width / 2f, size.height / 2f)
        when (stage) {
            is StreamTextStage -> drawCircle(
                color = color,
                radius = 2.dp.toPx(),
                center = center,
            )
            is StreamThoughtStage -> {
                drawCircle(color = colors.canvas, radius = 4.dp.toPx(), center = center)
                drawCircle(
                    color = color,
                    radius = 3.dp.toPx(),
                    center = center,
                    style = Stroke(width = 1.4.dp.toPx()),
                )
            }
            is StreamToolGroupStage -> {
                drawCircle(color = colors.canvas, radius = 5.dp.toPx(), center = center)
                drawCircle(
                    color = color,
                    radius = 4.dp.toPx(),
                    center = center,
                    style = Stroke(width = 1.5.dp.toPx()),
                )
                if (active) {
                    drawCircle(color = color, radius = 1.7.dp.toPx(), center = center)
                }
            }
        }
    }
}

/** 空时间线等待首个阶段时的加载占位：只扫光，不挤动后续内容。 */
@Composable
private fun StreamTimelineSkeleton() {
    Column(
        Modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.TIMELINE_SKELETON)
            .padding(start = TimelineGutter),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(Modifier.fillMaxWidth(.72f)) { AuiSkeleton(height = 11.dp) }
        Box(Modifier.fillMaxWidth(.54f)) { AuiSkeleton(height = 11.dp) }
        Box(Modifier.fillMaxWidth(.64f)) { AuiSkeleton(height = 11.dp) }
    }
}

@Composable
internal fun StreamStageContent(
    stage: StreamStage,
    streaming: Boolean = false,
    onOpenUrl: (String) -> Unit = {},
    onSend: (String) -> Unit = {},
    onInspect: () -> Unit = {},
) {
    when (stage) {
        is StreamThoughtStage -> ThoughtBlock(stage, onInspect)
        is StreamToolGroupStage -> ToolGroupBlock(stage, onInspect)
        is StreamTextStage -> ProcessTextStage(stage, streaming, onOpenUrl, onSend)
    }
}

private fun StreamToolGroupStage.runningLabel(): String {
    val running = steps.lastOrNull { it.status == StreamToolStatus.RUNNING }
    return when {
        command -> "正在运行命令"
        running?.category == "read" -> "正在读取文件"
        running?.category == "write" -> "正在修改文件"
        else -> "正在调用工具"
    }
}

/** 组标题：进行中「正在运行命令 · 3秒」；结束后「运行了 3 条命令」。 */
internal fun toolGroupTitle(group: StreamToolGroupStage, nowMs: Long): String {
    val runningLabel = group.runningLabel()
    val doneLabel = if (group.command) {
        "运行了 ${group.steps.size} 条命令"
    } else {
        "调用了 ${group.steps.size} 个工具"
    }
    if (!group.running) return doneLabel
    val seconds = formatStreamElapsed(group.elapsedMs(nowMs))
    return "$runningLabel · $seconds"
}

/**
 * 思考：单行斜体弱色文字，无边框、无展开按钮。
 *
 * 进行中由 ThinkingLoader 的细射线标出「正在想」，结束后射线收成对勾、整段变灰淡化，
 * 只保留一行摘要；点一下才展开全文——和 codex 的 reasoning 行一致。
 */
@Composable
private fun ThoughtBlock(stage: StreamThoughtStage, onInspect: () -> Unit) {
    var expanded by rememberSaveable(stage.id) { mutableStateOf(false) }
    val text = stage.text.trim()
    val summary = remember(text, stage.active) {
        if (stage.active) text.lineSequence().lastOrNull { it.isNotBlank() }.orEmpty()
        else firstThoughtLine(text)
    }
    if (summary.isBlank() && !stage.active) return
    val line = if (summary.isNotBlank()) summary else "正在思考…"
    val labelStyle = FluxTheme.type.caption.copy(
        fontSize = 12.5.sp,
        lineHeight = 19.sp,
        fontStyle = FontStyle.Italic,
    )
    val labelColor = V2Colors.ink(if (stage.active) .58f else .34f)
    // 同一段思考只在首次出现/收尾切换摘要时解码一次，后续流式token直接显示。
    val decodeKey = "${stage.id}:${stage.active}:${summary.isNotBlank()}"
    Column(
        Modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.REASONING),
    ) {
        AuiThinkingLoader(
            phases = listOf(line),
            phaseIndex = 0,
            done = !stage.active,
            startedAtMs = stage.startedAtMs,
            doneLabel = { summary },
            size = AuiThinkingSize.SM,
            variant = AuiThinkingVariant.PLAIN,
            textStyle = labelStyle,
            color = labelColor,
            labelModifier = Modifier
                .testTag(V2StreamTags.REASONING_BODY)
                .clip(RoundedCornerShape(6.dp))
                .clickable(
                    enabled = !stage.active && text.isNotBlank(),
                    role = Role.Button,
                ) {
                    if (!expanded) onInspect()
                    expanded = !expanded
                }
                .padding(vertical = 2.dp),
            labelContent = { labelText ->
                AuiDecodedText(
                    text = labelText,
                    style = labelStyle,
                    color = labelColor,
                    decodeKey = decodeKey,
                    maxLines = 1,
                )
            },
        )
        if (expanded && text.isNotBlank()) {
            Spacer(Modifier.height(2.dp))
            Text(
                text = text,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = 2.dp, end = 4.dp, bottom = 2.dp)
                    .testTag(V2StreamTags.REASONING_FULL),
                color = V2Colors.ink(.40f),
                fontSize = 12.5.sp,
                lineHeight = 19.sp,
                fontStyle = FontStyle.Italic,
            )
        }
    }
}

/** 思考摘要：取第一行非空文字，太长时截断由 Text 的 ellipsis 负责。 */
internal fun firstThoughtLine(text: String): String =
    text.lineSequence().firstOrNull { it.isNotBlank() }?.trim().orEmpty()

@Composable
private fun ProcessTextStage(
    stage: StreamTextStage,
    streaming: Boolean,
    onOpenUrl: (String) -> Unit,
    onSend: (String) -> Unit,
) {
    if (stage.text.isBlank()) return
    Column(
        Modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.text(stage.id))
            .padding(vertical = 2.dp),
    ) {
        RichMessageBody(
            stage.text,
            streaming = streaming,
            onOpenUrl = onOpenUrl,
            onAction = onSend,
            progress = true,
        )
    }
}

/**
 * 一组连续命令 / 工具：父级只有一行（`• 正在运行命令` / `运行了 3 条命令`），
 * 点开才展开组内每条；进行中默认展开，让 stdout 实时跟进。
 */
@Composable
private fun ToolGroupBlock(group: StreamToolGroupStage, onInspect: () -> Unit) {
    var manual by rememberSaveable(group.id) { mutableStateOf<Boolean?>(null) }
    val expanded = manual ?: group.active
    val nowMs = rememberTicker(group.running)
    AuiToolCallGroup(
        title = toolGroupTitle(group, nowMs),
        expanded = expanded,
        onExpandedChange = { next ->
            if (next) onInspect()
            manual = next
        },
        running = group.running,
        failedCount = group.steps.count { it.status == StreamToolStatus.FAILED },
        modifier = Modifier.testTag(V2StreamTags.group(group.id)),
        headerModifier = Modifier.testTag(V2StreamTags.groupToggle(group.id)),
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .padding(start = 9.dp)
                .timelineRail()
                .padding(start = 8.dp),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            group.steps.forEach { step ->
                key(step.id) { ToolStepRow(step, onInspect) }
            }
        }
    }
}

private fun Modifier.timelineRail(): Modifier = drawBehind {
    val width = 1.dp.toPx()
    drawLine(V2Colors.line, Offset(width / 2, 0f), Offset(width / 2, size.height), width)
}

/**
 * 单条命令/工具：affectUI ToolCallCard 一行式头部 + 状态计时；
 * stdout 按 output 增量逐行跟进：运行中显示最后几行，结束后只留最后一行；
 * 点开才看参数与完整输出。
 */
@Composable
internal fun ToolStepRow(step: StreamToolStep, onInspect: () -> Unit) {
    var open by rememberSaveable(step.id) { mutableStateOf(false) }
    val command = step.category == "command"
    val title = toolStepTitle(step)
    val subtitle = toolStepSubtitle(step, title)
    val tail = when {
        step.output.isBlank() -> emptyList()
        step.status == StreamToolStatus.RUNNING -> step.outputTail(OUTPUT_LIVE_LINES)
        else -> listOfNotNull(step.lastOutputLine.takeIf { it.isNotBlank() })
    }
    AuiToolCallCard(
        title = title,
        summary = subtitle,
        status = step.status.toAuiStatus(),
        command = command,
        args = toolStepArgs(step, title),
        result = step.output.takeIf { it.isNotBlank() },
        open = open,
        onOpenChange = { next ->
            if (next) onInspect()
            open = next
        },
        previewLines = tail,
        previewOverflow = if (step.status == StreamToolStatus.RUNNING && step.outputLineCount > OUTPUT_LIVE_LINES) {
            "… 共 ${step.outputLineCount} 行"
        } else {
            null
        },
        headerModifier = Modifier.testTag(V2StreamTags.tool(step.id)),
        bodyModifier = Modifier.testTag(V2StreamTags.toolBody(step.id)),
        previewModifier = Modifier.testTag(V2StreamTags.toolOutputTail(step.id)),
    )
}

private fun StreamToolStatus.toAuiStatus(): AuiToolStatus = when (this) {
    StreamToolStatus.RUNNING -> AuiToolStatus.RUNNING
    StreamToolStatus.DONE -> AuiToolStatus.SUCCESS
    StreamToolStatus.FAILED -> AuiToolStatus.ERROR
    StreamToolStatus.STOPPED -> AuiToolStatus.STOPPED
}

/** 展开后「参数」区：原始 detail + 涉及文件；与标题相同时不重复。 */
private fun toolStepArgs(step: StreamToolStep, title: String): String? {
    val lines = buildList {
        val detail = step.detail.trim()
        if (detail.isNotBlank() && detail != title) add(detail)
        if (step.paths.isNotEmpty()) {
            add("文件 · ${step.paths.take(3).joinToString(", ")}")
        }
    }
    return lines.joinToString("\n").ifBlank { null }
}

/** 命令行标题：命令用 detail 首行，工具用 name（都没有时退回 detail）。 */
internal fun toolStepTitle(step: StreamToolStep): String {
    val firstDetail = step.detail.lineSequence().firstOrNull()?.trim().orEmpty()
    return when {
        step.category == "command" -> firstDetail.ifBlank { step.name }
        step.name.isNotBlank() && step.name != "tool" -> step.name
        else -> firstDetail
    }.ifBlank { "tool" }
}

/** 标题后面的弱色补充：命令取参数首行，工具取 detail 首行；与标题相同时不重复。 */
internal fun toolStepSubtitle(step: StreamToolStep, title: String): String {
    val firstDetail = step.detail.lineSequence().firstOrNull()?.trim().orEmpty()
    val subtitle = when {
        step.category == "command" -> firstDetail.takeIf { it != title }.orEmpty()
        step.name.isNotBlank() && step.name != "tool" -> firstDetail
        else -> ""
    }
    return subtitle.takeIf { it.isNotBlank() && it != title }.orEmpty()
}

/** 运行中跟进的输出行数。 */
private const val OUTPUT_LIVE_LINES = 3

/** 本轮结束后的结算行：总用时 + 复制正文 / 执行详情。进行中的状态在 Working 行。 */
@Composable
internal fun StreamRunFooter(
    stream: StreamUiSnapshot,
    modifier: Modifier = Modifier,
    durationMs: Long? = null,
    onOpenTrace: (() -> Unit)? = null,
    onCopy: (() -> Unit)? = null,
) {
    val nowMs = rememberTicker(stream.liveActive)
    val elapsed = stream.elapsedMs(nowMs)
    val measured = durationMs ?: elapsed.takeIf {
        stream.runStartedAtMs > 0L && stream.runEndedAtMs != null
    }
    Row(
        modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.STATUS_FOOTER),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (measured != null) {
            Label(
                "共用时 ${formatRunDuration(measured)}",
                11f,
                V2Colors.ink(.60f),
                modifier = Modifier.weight(1f, fill = false),
            )
        }
        if (onCopy != null) FooterAction("复制正文", onCopy)
        if (onOpenTrace != null) FooterAction("执行详情", onOpenTrace)
    }
}

@Composable
private fun FooterAction(text: String, onClick: () -> Unit) {
    Label(
        text,
        11f,
        V2Colors.ink(.72f),
        modifier = Modifier
            .clip(RoundedCornerShape(7.dp))
            .clickable(role = Role.Button, onClick = onClick)
            .padding(horizontal = 7.dp, vertical = 10.dp),
        maxLines = 1,
    )
}

/**
 * 输入框上方的 Codex 式状态行：`◌ Working… 12秒 [停止]`。
 *
 * 文字用约 2s 一遍的扫光，耗时/Token 数字走 AuiNumberTicker；运行结束立即消失（扫光停止）。
 * 不属于消息列表，所以不会挤动时间线。
 * [running] 与 [stream] 任一处于活动态就显示，保证发送后到首个事件之间也有反馈。
 * 助理对话没有可停止的任务时传 [showStop] = false，只保留过程反馈。
 */
@Composable
internal fun StreamWorkingBar(
    stream: StreamUiSnapshot,
    running: Boolean,
    stopping: Boolean,
    onStop: () -> Unit,
    modifier: Modifier = Modifier,
    showStop: Boolean = true,
    tokens: Long? = null,
    /** 首轮响应还没任何过程行时，在 Working 行下方轮播轻量提示（TRAE 对话响应轮播内容）。 */
    waiting: Boolean = false,
) {
    val active = running || stream.liveActive
    if (!active || stream.cancelled || stream.terminalError != null) return
    val nowMs = rememberTicker(true)
    val elapsed = stream.elapsedMs(nowMs)
    Column(modifier.fillMaxWidth()) {
    Row(
        Modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.WORKING_BAR)
            .padding(horizontal = 20.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier
                .size(7.dp)
                .background(FluxTheme.colors.accent, CircleShape),
        )
        Spacer(Modifier.width(7.dp))
        AuiShimmerText(
            text = "Working…",
            active = true,
            style = FluxTheme.type.caption.copy(fontWeight = FontWeight.Medium),
            color = FluxTheme.colors.secondary,
            durationMs = 2_000,
            maxLines = 1,
            modifier = Modifier.testTag(V2StreamTags.WORKING_LABEL),
        )
        if (elapsed >= 1_000L) {
            Spacer(Modifier.width(7.dp))
            AuiNumberTicker(
                value = elapsed / 1_000L,
                format = { formatRunDuration(it * 1_000L) },
                durationMs = 320,
                textStyle = FluxTheme.type.micro.copy(
                    fontFamily = FontFamily.Monospace,
                    fontFeatureSettings = "tnum",
                ),
                color = V2Colors.ink(.40f),
                modifier = Modifier.testTag(V2StreamTags.WORKING_ELAPSED),
            )
        }
        if (tokens != null) {
            Spacer(Modifier.width(7.dp))
            AuiNumberTicker(
                value = tokens,
                format = { if (it == 1L) "1 token" else "$it tokens" },
                durationMs = 320,
                textStyle = FluxTheme.type.micro.copy(
                    fontFamily = FontFamily.Monospace,
                    fontFeatureSettings = "tnum",
                ),
                color = V2Colors.ink(.40f),
            )
        }
        Spacer(Modifier.weight(1f))
        when {
            !showStop -> Unit
            stopping -> Label("正在停止…", 10.5f, V2Colors.ink(.42f))
            else -> Row(
                Modifier
                    .testTag(V2StreamTags.WORKING_STOP)
                    .clip(RoundedCornerShape(999.dp))
                    .border(1.dp, V2Colors.ink(.16f), RoundedCornerShape(999.dp))
                    .clickable(role = Role.Button, onClick = onStop)
                    .padding(horizontal = 9.dp, vertical = 3.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(Modifier.size(6.dp).background(V2Colors.ink(.62f), RoundedCornerShape(1.dp)))
                Spacer(Modifier.width(5.dp))
                Label("停止", 10.5f, V2Colors.ink(.62f), maxLines = 1)
            }
        }
    }
    if (waiting) StreamWaitingTips()
    }
}

/** 等待首轮响应时的轮播提示：每 4s 换一条，出现过程行后由调用方撤下。 */
private val STREAM_WAITING_TIPS = listOf(
    "点停止可随时中断本轮执行",
    "命令输出会逐行实时更新，不用等结束",
    "「更多 → 团队模式」可以让多个子 Agent 协同",
    "长按气泡可以复制或引用消息",
)

@Composable
private fun StreamWaitingTips() {
    var index by remember { mutableIntStateOf(0) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(4_000)
            index = (index + 1) % STREAM_WAITING_TIPS.size
        }
    }
    Label(
        STREAM_WAITING_TIPS[index],
        10.5f,
        V2Colors.ink(.38f),
        maxLines = 1,
        modifier = Modifier.padding(start = 34.dp, top = 2.dp),
    )
}

/**
 * 进行中的秒表：只在 active 时每秒推一次；结束后用阶段自己的 endedAtMs 冻结。
 * 不用无限动画，避免测试时钟一直有待处理帧。
 */
@Composable
internal fun rememberTicker(active: Boolean): Long {
    var nowMs by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(active) {
        if (active) {
            while (true) {
                nowMs = System.currentTimeMillis()
                delay(1000L)
            }
        }
    }
    return nowMs
}

@Composable
internal fun StreamErrorRow(line: StreamErrorLine) {
    Row(
        Modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.ERROR)
            .clip(RoundedCornerShape(10.dp))
            .background(V2Colors.rose.copy(alpha = .07f))
            .border(1.dp, V2Colors.rose.copy(alpha = .2f), RoundedCornerShape(10.dp))
            .padding(horizontal = 9.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(5.dp).background(V2Colors.rose, CircleShape))
        Spacer(Modifier.width(7.dp))
        Label(line.text, 9.5f, V2Colors.rose, maxLines = 4)
    }
}

/**
 * 连接/终态错误的行内状态：不遮罩、不弹窗，只占列表尾部一行。
 * 终态错误保留已生成内容，并在右侧给「重试」。
 */
@Composable
internal fun StreamStatusRow(
    stream: StreamUiSnapshot,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val error = stream.terminalError
    val reconnecting = stream.connection == StreamConnection.RECONNECTING
    val failed = stream.connection == StreamConnection.FAILED
    if (error == null && !reconnecting && !failed && !stream.cancelled) return
    Row(
        modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.STATUS)
            .padding(horizontal = 4.dp, vertical = 4.dp),
        horizontalArrangement = Arrangement.Center,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        val text = when {
            error != null -> "生成中断：$error"
            reconnecting -> "连接中断，正在重连…"
            failed -> stream.connectionError ?: "实时连接已断开，正在运行的任务可继续"
            else -> "已停止生成"
        }
        val color = if (error != null || failed) {
            V2Colors.rose
        } else {
            V2Colors.ink(.42f)
        }
        Label(text, 10f, color, mono = error == null && !stream.cancelled, maxLines = 2)
        if (failed) {
            Spacer(Modifier.width(8.dp))
            Label(
                "重试",
                10f,
                V2Colors.cyan700,
                weight = FontWeight.Medium,
                modifier = Modifier
                    .testTag(V2StreamTags.RETRY)
                    .clip(RoundedCornerShape(6.dp))
                    .clickable(onClick = onRetry)
                    .padding(horizontal = 4.dp, vertical = 2.dp),
            )
        }
    }
}

/** 悬浮在消息区右下角的「回到最新」：离开底部后出现，有新内容时换文案。 */
@Composable
internal fun JumpToBottomButton(
    hasNewContent: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier
            .testTag(V2StreamTags.JUMP_TO_BOTTOM)
            .clip(RoundedCornerShape(999.dp))
            .background(V2Colors.surface(.94f))
            .border(1.dp, V2Colors.line, RoundedCornerShape(999.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 11.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Outlined.ArrowDownward,
            contentDescription = "回到最新",
            tint = V2Colors.ink(.62f),
            modifier = Modifier.size(13.dp),
        )
        Spacer(Modifier.width(4.dp))
        Label(
            if (hasNewContent) "有新内容" else "回到最新",
            10f,
            V2Colors.ink(.66f),
            weight = FontWeight.Medium,
        )
    }
}

/** 运行时长：21秒 / 1分32秒 / 1小时5分。 */
internal fun formatRunDuration(elapsedMs: Long): String {
    val totalSeconds = (elapsedMs.coerceAtLeast(0L) / 1_000L).coerceAtMost(99_999_999L)
    if (totalSeconds < 60L) return "${totalSeconds}秒"
    val minutes = totalSeconds / 60L
    val seconds = totalSeconds % 60L
    if (minutes < 60L) {
        return if (seconds == 0L) "${minutes}分" else "${minutes}分${seconds}秒"
    }
    val hours = minutes / 60L
    val restMinutes = minutes % 60L
    return if (restMinutes == 0L) "${hours}小时" else "${hours}小时${restMinutes}分"
}

/** 思考/命令用时：不足 1 秒显示 0 秒，避免流式头几帧出现奇怪的小数。 */
internal fun formatStreamElapsed(elapsedMs: Long): String {
    val seconds = (elapsedMs.coerceAtLeast(0L) / 1000L).coerceAtMost(99_999L)
    return "${seconds}秒"
}

