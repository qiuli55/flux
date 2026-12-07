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
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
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
import androidx.compose.ui.text.font.FontWeight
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
    const val STATUS = "v2_stream_status"
    const val RETRY = "v2_stream_retry"
    const val ERROR = "v2_stream_error"
    const val JUMP_TO_BOTTOM = "v2_stream_jump_bottom"

    fun activity(id: String): String = "v2_stream_activity_$id"
    fun text(id: String): String = "v2_stream_text_$id"
    fun group(id: String): String = "v2_stream_group_$id"
    fun groupToggle(id: String): String = "v2_stream_group_toggle_$id"
    fun tool(id: String): String = "v2_stream_tool_$id"
    fun toolBody(id: String): String = "v2_stream_tool_body_$id"
    fun toolStatus(id: String): String = "v2_stream_tool_status_$id"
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

internal sealed interface StreamTimelineRow {
    val id: String

    data class Note(val stage: StreamTextStage) : StreamTimelineRow {
        override val id: String get() = stage.id
    }

    data class Activity(val stages: List<StreamStage>) : StreamTimelineRow {
        override val id: String get() = stages.first().id
    }
}

/** 保留小结的顺序，只有彼此相邻的技术步骤合在同一个折叠行里。 */
internal fun List<StreamStage>.timelineRows(): List<StreamTimelineRow> {
    val visible = filterNot { it is StreamTextStage && it.text.isBlank() }
    return buildList {
        var start = 0
        visible.forEachIndexed { index, stage ->
            if (stage is StreamTextStage) {
                if (start < index) add(StreamTimelineRow.Activity(visible.subList(start, index)))
                add(StreamTimelineRow.Note(stage))
                start = index + 1
            }
        }
        if (start < visible.size) add(StreamTimelineRow.Activity(visible.subList(start, visible.size)))
    }
}

internal fun LazyListScope.streamTimeline(
    rows: List<StreamTimelineRow>,
    errorLines: List<StreamErrorLine>,
    currentStageId: String?,
    modifier: Modifier = Modifier,
    onOpenUrl: (String) -> Unit = {},
    onSend: (String) -> Unit = {},
    onInspect: () -> Unit = {},
) {
    items(rows, key = { "stream-stage-${it.id}" }) { row ->
        Column(Modifier.fillMaxWidth().then(modifier)) {
            when (row) {
                is StreamTimelineRow.Note -> StreamStageContent(
                    row.stage,
                    streaming = row.id == currentStageId,
                    onOpenUrl = onOpenUrl,
                    onSend = onSend,
                )
                is StreamTimelineRow.Activity -> StreamActivityBlock(
                    row,
                    isCurrent = currentStageId != null && row.stages.last().id == currentStageId,
                    onInspect = onInspect,
                )
            }
        }
    }
    if (errorLines.isNotEmpty()) {
        item(key = "stream-errors") {
            Column(modifier, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                errorLines.forEach { line -> StreamErrorRow(line) }
            }
        }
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

@Composable
private fun StreamActivityBlock(
    row: StreamTimelineRow.Activity,
    isCurrent: Boolean,
    onInspect: () -> Unit,
) {
    var expanded by rememberSaveable(row.id) { mutableStateOf(false) }
    val tools = row.stages.filterIsInstance<StreamToolGroupStage>().flatMap { it.steps }
    val current = row.stages.last()
    val title = when {
        isCurrent && current is StreamThoughtStage && current.active -> "思考中…"
        isCurrent && current is StreamToolGroupStage && current.running -> current.runningLabel() + "…"
        isCurrent -> "工作中…"
        tools.isEmpty() -> "思考过程"
        else -> "执行过程"
    }
    val finished = tools.count { it.status != StreamToolStatus.RUNNING }
    val failed = tools.count { it.status == StreamToolStatus.FAILED }
    val count = when {
        failed > 0 -> "$failed 项失败"
        finished > 0 -> "$finished 项"
        else -> ""
    }
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier
                .fillMaxWidth()
                .testTag(V2StreamTags.activity(row.id))
                .stageDisclosure(expanded) {
                    if (!expanded) onInspect()
                    expanded = !expanded
                },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(Modifier.size(15.dp), contentAlignment = Alignment.Center) {
                if (isCurrent) {
                    PulseDot(color = V2Colors.accent, size = 6.dp)
                } else {
                    Icon(
                        if (tools.isEmpty()) Icons.Outlined.Lightbulb else Icons.Outlined.Terminal,
                        contentDescription = null,
                        tint = V2Colors.ink(.51f),
                        modifier = Modifier.size(15.dp),
                    )
                }
            }
            Spacer(Modifier.width(8.dp))
            Label(title, 12f, V2Colors.ink(.70f), FontWeight.Medium)
            if (count.isNotBlank()) {
                Spacer(Modifier.width(8.dp))
                Label(count, 11f, if (failed > 0) V2Colors.rose else V2Colors.ink(.56f))
            }
            Spacer(Modifier.width(6.dp))
            StageChevron(expanded)
        }
        if (expanded) {
            Column(
                Modifier.fillMaxWidth().padding(start = 7.dp).timelineRail().padding(start = 10.dp),
            ) {
                row.stages.forEach { stage ->
                    key(stage.id) { StreamStageContent(stage, onInspect = onInspect) }
                }
            }
        }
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

/**
 * 进行中状态文案：思考中 / 正在运行命令 / 正在调用工具 / 工作中。
 * 纯函数，JVM 单测可直接断言；UI 与 reducer 都不需要知道是哪个 Agent。
 */
internal fun streamActivityLabel(stream: StreamUiSnapshot): String? {
    if (!stream.liveActive) return null
    return when (val last = stream.stages.lastOrNull()) {
        is StreamThoughtStage -> if (last.active) "思考中" else "工作中"
        is StreamToolGroupStage ->
            if (last.running) {
                last.runningLabel()
            } else {
                "工作中"
            }

        is StreamTextStage -> "工作中"
        null -> stream.liveLabel?.removeSuffix("…") ?: "工作中"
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

@Composable
private fun ThoughtBlock(stage: StreamThoughtStage, onInspect: () -> Unit) {
    var manual by rememberSaveable(stage.id) { mutableStateOf<Boolean?>(null) }
    val expanded = manual ?: stage.active
    val duration = stage.elapsedMs(stage.endedAtMs ?: stage.startedAtMs)
    Column(Modifier.fillMaxWidth()) {
        Row(
            Modifier
                .fillMaxWidth()
                .testTag(V2StreamTags.REASONING)
                .stageDisclosure(expanded) {
                    if (!expanded) onInspect()
                    manual = !expanded
                },
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                Icons.Outlined.Lightbulb,
                contentDescription = null,
                tint = V2Colors.ink(.57f),
                modifier = Modifier.size(17.dp),
            )
            Spacer(Modifier.width(8.dp))
            if (stage.active) {
                ShimmerLabel("思考中…", 13f)
            } else {
                Label("思考过程", 13f, V2Colors.ink(.72f), FontWeight.Medium)
                if (duration >= 1000L) {
                    Spacer(Modifier.width(8.dp))
                    Label(formatStreamElapsed(duration), 11f, V2Colors.ink(.54f))
                }
            }
            Spacer(Modifier.width(7.dp))
            StageChevron(expanded)
        }
        if (expanded && stage.text.isNotBlank()) {
            Label(
                stage.text,
                13f,
                V2Colors.ink(.66f),
                maxLines = if (manual == true) Int.MAX_VALUE else 8,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = 25.dp, bottom = 4.dp)
                    .testTag(V2StreamTags.REASONING_BODY),
            )
        }
    }
}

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
            .timelineRail()
            .padding(start = 11.dp)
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
            Icon(
                if (group.command) Icons.Outlined.Terminal else Icons.Outlined.Build,
                contentDescription = null,
                tint = if (group.running) V2Colors.accent else V2Colors.ink(.57f),
                modifier = Modifier.size(17.dp),
            )
            Spacer(Modifier.width(8.dp))
            Label(
                toolGroupTitle(group, nowMs),
                13f,
                V2Colors.ink(.72f),
                weight = FontWeight.Medium,
                maxLines = 1,
                modifier = Modifier.weight(1f, fill = false),
            )
            Spacer(Modifier.width(7.dp))
            StageChevron(expanded)
        }
        if (expanded) {
            Column(
                Modifier.fillMaxWidth().padding(start = 8.dp).timelineRail().padding(start = 9.dp),
            ) {
                group.steps.forEach { step ->
                    key(step.id) { ToolStepRow(step, onInspect) }
                }
            }
        }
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
        tint = V2Colors.ink(.58f),
        modifier = Modifier.size(17.dp),
    )
}

/**
 * 单条命令/工具：默认一行（运行/调用 + 名称 + 状态），点开才看参数与输出。
 * 输出放在深色等宽块里并限高滚动，不把一屏铺满。
 */
@Composable
private fun ToolStepRow(step: StreamToolStep, onInspect: () -> Unit) {
    var open by rememberSaveable(step.id) { mutableStateOf(false) }
    val command = step.category == "command"
    val title = when {
        command -> step.detail.lineSequence().firstOrNull()?.trim().orEmpty()
            .ifBlank { step.name }

        step.name.isNotBlank() -> step.name
        else -> step.detail.lineSequence().firstOrNull()?.trim().orEmpty()
    }.ifBlank { "tool" }
    Row(
        Modifier
            .fillMaxWidth()
            .testTag(V2StreamTags.tool(step.id))
            .stageDisclosure(open) {
                if (!open) onInspect()
                open = !open
            }
            .padding(horizontal = 4.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Label(if (command) "运行" else "调用", 11f, V2Colors.ink(.59f))
        Spacer(Modifier.width(7.dp))
        Label(
            title,
            12f,
            V2Colors.ink(.76f),
            weight = FontWeight.Medium,
            mono = true,
            maxLines = 1,
            modifier = Modifier.weight(1f, fill = false)
                .clip(RoundedCornerShape(5.dp))
                .background(V2Colors.ink(.06f))
                .padding(horizontal = 5.dp, vertical = 2.dp),
        )
        Spacer(Modifier.width(7.dp))
        Row(
            Modifier.testTag(V2StreamTags.toolStatus(step.id)),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            when (step.status) {
                StreamToolStatus.RUNNING -> PulseDot(color = V2Colors.blue, size = 7.dp)
                StreamToolStatus.DONE -> Icon(
                    Icons.Outlined.Check,
                    contentDescription = "完成",
                    tint = V2Colors.emerald,
                    modifier = Modifier.size(12.dp),
                )

                StreamToolStatus.FAILED -> Icon(
                    Icons.Outlined.Close,
                    contentDescription = "失败",
                    tint = V2Colors.rose,
                    modifier = Modifier.size(12.dp),
                )
                StreamToolStatus.STOPPED -> Icon(
                    Icons.Outlined.Remove,
                    contentDescription = "已停止",
                    tint = V2Colors.ink(.58f),
                    modifier = Modifier.size(12.dp),
                )
            }
        }
        Spacer(Modifier.width(6.dp))
        StageChevron(open)
    }
    if (open) {
        Column(
            Modifier
                .fillMaxWidth()
                .testTag(V2StreamTags.toolBody(step.id))
                .padding(start = 8.dp, end = 4.dp, bottom = 6.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            if (step.detail.isNotBlank() && step.detail.trim() != title) {
                Label("参数", 8f, V2Colors.ink(.34f), mono = true)
                Text(
                    text = step.detail,
                    color = V2Colors.ink(.60f),
                    fontSize = 12.sp,
                    lineHeight = 18.sp,
                    fontFamily = FontFamily.Monospace,
                )
            }
            if (step.paths.isNotEmpty()) {
                Label("文件 · ${step.paths.take(3).joinToString(", ")}", 8f, V2Colors.ink(.38f), mono = true)
            }
            if (step.output.isNotBlank()) {
                Label("输出", 8f, V2Colors.ink(.34f), mono = true)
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
                        fontSize = 12.sp,
                        lineHeight = 18.sp,
                        fontFamily = FontFamily.Monospace,
                    )
                }
            }
        }
    }
}

/** 本轮底部显示实时状态或结算用时。复制入口只取正文。 */
@Composable
internal fun StreamRunFooter(
    stream: StreamUiSnapshot,
    modifier: Modifier = Modifier,
    durationMs: Long? = null,
    onOpenTrace: (() -> Unit)? = null,
    onCopy: (() -> Unit)? = null,
) {
    val label = streamActivityLabel(stream)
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
        if (label != null) {
            PulseDot(color = V2Colors.accent, size = 7.dp)
            Label("$label…", 12f, V2Colors.ink(.62f), modifier = Modifier.weight(1f, fill = false))
            if (elapsed >= 1000L) Label(formatStreamElapsed(elapsed), 11f, V2Colors.ink(.55f))
        } else {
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

/** 「思考中」的扫光文字：只在进行中出现，结束后立即换成普通静态文字。 */
@Composable
private fun ShimmerLabel(text: String, size: Float) {
    if (LocalReduceMotion.current) {
        Label(text, size, V2Colors.ink(.72f), FontWeight.Medium)
        return
    }
    val transition = rememberInfiniteTransition(label = "shimmer")
    val progress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(tween(1500, easing = LinearEasing), RepeatMode.Restart),
        label = "shimmer-progress",
    )
    val brush = Brush.linearGradient(
        colors = listOf(V2Colors.ink(.42f), V2Colors.ink(.95f), V2Colors.ink(.42f)),
        start = Offset(progress * 900f - 300f, 0f),
        end = Offset(progress * 900f, 0f),
    )
    Text(
        text = text,
        style = TextStyle(
            brush = brush,
            fontSize = size.sp,
            fontWeight = FontWeight.Medium,
            fontFamily = FontFamily.Monospace,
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
