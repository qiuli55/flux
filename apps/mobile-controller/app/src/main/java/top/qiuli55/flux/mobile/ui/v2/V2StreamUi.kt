package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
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
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowDownward
import androidx.compose.material.icons.outlined.Build
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.automirrored.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.Lightbulb
import androidx.compose.material.icons.outlined.Remove
import androidx.compose.material.icons.outlined.Terminal
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.key
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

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

/**
 * 本轮工作流：思考 / 正文 / 命令全部在同一条时间线里，行间距很小，
 * 视觉上是一个连续过程而不是若干消息块。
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
) {
    Column(
        modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        rows.forEach { row ->
            key(row.id) {
                StreamStageContent(
                    row.stage,
                    streaming = row.id == currentStageId,
                    onOpenUrl = onOpenUrl,
                    onSend = onSend,
                    onInspect = onInspect,
                )
            }
        }
        errorLines.forEach { line -> StreamErrorRow(line) }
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
 * 进行中显示最后一句 + 扫光；结束后整段变灰淡化，只保留一行摘要，
 * 点一下才展开全文——和 codex 的 reasoning 行一致。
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
    Column(
        Modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.REASONING),
    ) {
        val line = if (summary.isNotBlank()) summary else "正在思考…"
        Text(
            text = line,
            modifier = Modifier
                .fillMaxWidth()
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
            color = V2Colors.ink(if (stage.active) .58f else .34f),
            fontSize = 12.5.sp,
            lineHeight = 19.sp,
            fontStyle = FontStyle.Italic,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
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
    Column(Modifier.fillMaxWidth().testTag(V2StreamTags.group(group.id))) {
        Row(
            Modifier
                .fillMaxWidth()
                .testTag(V2StreamTags.groupToggle(group.id))
                .stageDisclosure(expanded) {
                    if (!expanded) onInspect()
                    manual = !expanded
                },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            GroupStatusDot(group.running, group.steps.any { it.status == StreamToolStatus.FAILED })
            Spacer(Modifier.width(7.dp))
            Label(
                toolGroupTitle(group, nowMs),
                12.5f,
                if (group.active) V2Colors.ink(.68f) else V2Colors.ink(.52f),
                weight = FontWeight.Medium,
                maxLines = 1,
                modifier = Modifier.weight(1f, fill = false),
            )
            Spacer(Modifier.width(5.dp))
            StageChevron(expanded)
        }
        if (expanded) {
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
}

/** 组头的状态圆点：运行中呼吸，全成功转绿，有失败转红。 */
@Composable
private fun GroupStatusDot(running: Boolean, failed: Boolean) {
    when {
        running -> PulseDot(color = V2Colors.accent, size = 6.dp)
        failed -> Box(Modifier.size(6.dp).background(V2Colors.rose, CircleShape))
        else -> Box(Modifier.size(6.dp).background(V2Colors.ink(.28f), CircleShape))
    }
}

private fun Modifier.timelineRail(): Modifier = drawBehind {
    val width = 1.dp.toPx()
    drawLine(V2Colors.line, Offset(width / 2, 0f), Offset(width / 2, size.height), width)
}

private fun Modifier.stageDisclosure(expanded: Boolean, onClick: () -> Unit): Modifier =
    this.clip(RoundedCornerShape(8.dp))
        .semantics { stateDescription = if (expanded) "已展开" else "已收起" }
        .clickable(role = Role.Button, onClick = onClick)
        .heightIn(min = 44.dp)

@Composable
private fun StageChevron(expanded: Boolean) {
    Icon(
        if (expanded) Icons.Outlined.KeyboardArrowDown else Icons.AutoMirrored.Outlined.KeyboardArrowRight,
        contentDescription = null,
        tint = V2Colors.ink(.42f),
        modifier = Modifier.size(14.dp),
    )
}

/**
 * 单条命令/工具：一行 `• name detail`，行尾是状态（运行中呼吸圆点 / ✓ / ✗）。
 *
 * stdout 按 output 增量逐行跟进：运行中显示最后几行（默认 3 行，等宽弱色），
 * 结束后只留最后一行；点开才看参数与完整输出。
 */
@Composable
private fun ToolStepRow(step: StreamToolStep, onInspect: () -> Unit) {
    var open by rememberSaveable(step.id) { mutableStateOf(false) }
    val command = step.category == "command"
    val title = toolStepTitle(step)
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier
                .fillMaxWidth()
                .testTag(V2StreamTags.tool(step.id))
                .stageDisclosure(open) {
                    if (!open) onInspect()
                    open = !open
                },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.size(13.dp), contentAlignment = Alignment.Center) {
                when (step.status) {
                    StreamToolStatus.RUNNING -> PulseDot(color = V2Colors.accent, size = 5.dp)
                    StreamToolStatus.DONE -> Label("✓", 11f, V2Colors.emerald, mono = true)
                    StreamToolStatus.FAILED -> Label("✗", 11f, V2Colors.rose, mono = true)
                    StreamToolStatus.STOPPED -> Label("–", 11f, V2Colors.ink(.42f), mono = true)
                }
            }
            Spacer(Modifier.width(5.dp))
            Row(
                Modifier
                    .testTag(V2StreamTags.toolStatus(step.id))
                    .weight(1f, fill = false),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                // 一行 `• name detail`：命令名在前，参数/路径用弱色跟在后面。
                Label(
                    title,
                    12f,
                    V2Colors.ink(if (step.status == StreamToolStatus.RUNNING) .78f else .62f),
                    mono = command,
                    maxLines = 1,
                    modifier = Modifier.weight(1f, fill = false),
                )
                val extra = toolStepSubtitle(step, title)
                if (extra.isNotBlank()) {
                    Spacer(Modifier.width(6.dp))
                    Label(
                        extra,
                        11f,
                        V2Colors.ink(.38f),
                        mono = true,
                        maxLines = 1,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                }
            }
        }
        // stdout 跟进：运行中滚动展示尾部几行；结束后只剩最后一行。
        val tail = when {
            step.output.isBlank() -> emptyList()
            step.status == StreamToolStatus.RUNNING -> step.outputTail(OUTPUT_LIVE_LINES)
            else -> listOfNotNull(step.lastOutputLine.takeIf { it.isNotBlank() })
        }
        if (tail.isNotEmpty()) {
            Column(
                Modifier
                    .fillMaxWidth()
                    .testTag(V2StreamTags.toolOutputTail(step.id))
                    .padding(start = 18.dp, top = 1.dp, bottom = 2.dp),
                verticalArrangement = Arrangement.spacedBy(1.dp),
            ) {
                tail.forEach { line ->
                    Label(
                        line,
                        11f,
                        V2Colors.ink(if (step.status == StreamToolStatus.RUNNING) .50f else .38f),
                        mono = true,
                        maxLines = 1,
                    )
                }
                if (step.status == StreamToolStatus.RUNNING && step.outputLineCount > OUTPUT_LIVE_LINES) {
                    Label(
                        "… 共 ${step.outputLineCount} 行",
                        10f,
                        V2Colors.ink(.30f),
                        mono = true,
                        maxLines = 1,
                    )
                }
            }
        }
        if (open) {
            Column(
                Modifier
                    .fillMaxWidth()
                    .testTag(V2StreamTags.toolBody(step.id))
                    .padding(start = 18.dp, end = 4.dp, top = 2.dp, bottom = 4.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp),
            ) {
                if (step.detail.isNotBlank() && step.detail.trim() != title) {
                    Label(step.detail, 11f, V2Colors.ink(.48f), mono = true)
                }
                if (step.paths.isNotEmpty()) {
                    Label("文件 · ${step.paths.take(3).joinToString(", ")}", 10f, V2Colors.ink(.38f), mono = true)
                }
                if (step.output.isNotBlank()) {
                    Box(
                        Modifier
                            .fillMaxWidth()
                            .heightIn(max = 180.dp)
                            .clip(RoundedCornerShape(8.dp))
                            .background(OutputBackground)
                            .padding(horizontal = 9.dp, vertical = 7.dp),
                    ) {
                        Text(
                            text = step.output,
                            modifier = Modifier
                                .fillMaxWidth()
                                .verticalScroll(rememberScrollState()),
                            color = OutputForeground,
                            fontSize = 11.5.sp,
                            lineHeight = 17.sp,
                            fontFamily = FontFamily.Monospace,
                        )
                    }
                }
            }
        }
    }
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

/** 组内/状态行的蓝色脉冲圆点：进行中语义，完成后由绿色对勾替换。 */
@Composable
private fun PulseDot(color: Color, size: androidx.compose.ui.unit.Dp) {
    if (LocalReduceMotion.current) {
        Box(Modifier.size(size).background(color, CircleShape))
        return
    }
    val transition = rememberInfiniteTransition(label = "pulse")
    val alpha by transition.animateFloat(
        initialValue = 1f,
        targetValue = .25f,
        animationSpec = infiniteRepeatable(tween(900), RepeatMode.Reverse),
        label = "pulse-alpha",
    )
    Box(Modifier.size(size).background(color.copy(alpha = alpha), CircleShape))
}

/**
 * 输入框上方的 Codex 式状态行：`● Working… 扫光 · 12秒 [停止]`。
 *
 * 运行结束（或用户停止）立即消失；不属于消息列表，所以不会挤动时间线。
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
) {
    val active = running || stream.liveActive
    if (!active || stream.cancelled || stream.terminalError != null) return
    val nowMs = rememberTicker(true)
    val elapsed = stream.elapsedMs(nowMs)
    Row(
        modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.WORKING_BAR)
            .padding(horizontal = 20.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        PulseDot(color = V2Colors.accent, size = 6.dp)
        Spacer(Modifier.width(7.dp))
        WorkingShimmerLabel(
            "Working…",
            12f,
            modifier = Modifier.testTag(V2StreamTags.WORKING_LABEL),
        )
        if (elapsed >= 1_000L) {
            Spacer(Modifier.width(7.dp))
            Label(
                formatRunDuration(elapsed),
                10.5f,
                V2Colors.ink(.40f),
                mono = true,
                modifier = Modifier.testTag(V2StreamTags.WORKING_ELAPSED),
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
}

/** Working… 的扫光：弱色文字上扫过一条更亮的渐变；减少动态时退化为静态。 */
@Composable
private fun WorkingShimmerLabel(text: String, size: Float, modifier: Modifier = Modifier) {
    if (LocalReduceMotion.current) {
        Label(text, size, V2Colors.ink(.62f), FontWeight.Medium, modifier = modifier)
        return
    }
    val transition = rememberInfiniteTransition(label = "working-shimmer")
    val progress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(1400, easing = LinearEasing), RepeatMode.Restart),
        label = "working-shimmer-progress",
    )
    val brush = Brush.linearGradient(
        colors = listOf(V2Colors.ink(.38f), V2Colors.ink(.90f), V2Colors.ink(.38f)),
        start = Offset(progress * 260f - 90f, 0f),
        end = Offset(progress * 260f, 0f),
    )
    Text(
        text = text,
        modifier = modifier,
        style = TextStyle(
            brush = brush,
            fontSize = size.sp,
            fontWeight = FontWeight.Medium,
        ),
    )
}

/**
 * 进行中的秒表：只在 active 时每秒推一次；结束后用阶段自己的 endedAtMs 冻结。
 * 不用无限动画，避免测试时钟一直有待处理帧。
 */
@Composable
private fun rememberTicker(active: Boolean): Long {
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
private fun StreamErrorRow(line: StreamErrorLine) {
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

/** 工具输出块：深浅主题都用深色底，和参考页的等宽输出一致。 */
private val OutputBackground = Color(0xFF0A0A0B)
private val OutputForeground = Color(0xFFF4F4F5)
