package top.qiuli55.flux.mobile.ui.v2

import android.content.Context
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp

/** Projection only. The reducer owns call IDs, replay deduplication and partial output. */
internal data class WorkPhase(val stages: List<StreamStage>) {
    val id = stages.first().id
    val message = stages.singleOrNull() as? StreamTextStage
    val tools = stages.filterIsInstance<StreamToolGroupStage>().flatMap { it.steps }
    val thoughts = stages.filterIsInstance<StreamThoughtStage>()
    val running = tools.filter { it.status == StreamToolStatus.RUNNING }
    val failures = tools.filter { it.status == StreamToolStatus.FAILED }
    val stopped = tools.count { it.status == StreamToolStatus.STOPPED }
    val summary: String = buildList {
        if (thoughts.isNotEmpty()) add("思考 ${thoughts.size} 次")
        tools.groupingBy { it.activity() }.eachCount().forEach { (kind, n) ->
            add("$kind $n 次")
        }
        if (stopped > 0) add("$stopped 次中止")
    }.joinToString(" · ")

    fun elapsed(now: Long): Long {
        val start = stages.mapNotNull {
            when (it) {
                is StreamToolGroupStage -> it.startedAtMs
                is StreamThoughtStage -> it.startedAtMs
                else -> null
            }?.takeIf { time -> time > 0 }
        }.minOrNull() ?: return 0
        val end = stages.maxOf {
            when (it) {
                is StreamToolGroupStage -> it.endedAtMs ?: if (it.active) now else it.startedAtMs
                is StreamThoughtStage -> it.endedAtMs ?: if (it.active) now else it.startedAtMs
                else -> 0L
            }
        }
        return (end - start).coerceAtLeast(0)
    }
}

// Some SDKs emit a namespaced or camelCase name with category "other".
internal fun StreamToolStep.activity(): String {
    val tool = name.substringAfterLast("__").substringAfterLast('.').lowercase()
        .replace("_", "").replace("-", "")
    return when {
        category == "command" -> "命令"
        tool in setOf("grep", "glob", "search", "websearch", "codesearch", "findfiles", "searchfiles", "grepsearch") -> "搜索"
        category == "read" -> "读取"
        category == "write" -> "编辑"
        tool in setOf("bash", "shell", "execcommand", "runcommand", "runshellcommand", "commandexecution", "terminal", "powershell") -> "命令"
        tool in setOf("read", "readfile", "readfiles", "view", "viewfile", "listdir", "listdirectory") -> "读取"
        tool in setOf("edit", "editfile", "write", "writefile", "filechange", "applypatch", "replace", "multiedit", "strreplace") -> "编辑"
        else -> "工具调用"
    }
}

internal fun workPhases(rows: List<StreamTimelineRow>): List<WorkPhase> = buildList {
    val buffer = mutableListOf<StreamStage>()
    fun flush() {
        if (buffer.isNotEmpty()) {
            add(WorkPhase(buffer.toList()))
            buffer.clear()
        }
    }
    for ((stage) in rows) {
        if (stage is StreamTextStage) {
            if (stage.text.isBlank()) continue
            flush()
            add(WorkPhase(listOf(stage)))
        } else {
            buffer.add(stage)
        }
    }
    flush()
}

private enum class Density(val label: String) { GROUP("聚合"), FULL("详细"), MINIMAL("极简") }

@Composable
internal fun ConversationFlow(
    runId: String,
    rows: List<StreamTimelineRow>,
    errorLines: List<StreamErrorLine>,
    currentStageId: String?,
    live: Boolean,
    modifier: Modifier = Modifier,
    onOpenUrl: (String) -> Unit,
    onSend: (String) -> Unit,
    onInspect: () -> Unit,
) {
    val prefs = LocalContext.current.getSharedPreferences("conversation_flow", Context.MODE_PRIVATE)
    var density by remember { mutableStateOf(
        Density.entries.find { it.name == prefs.getString("density", null) } ?: Density.GROUP
    ) }
    val phases = remember(rows) { workPhases(rows) }
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(5.dp)) {
        if (phases.any { it.message == null }) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                val count = phases.sumOf { it.tools.size }
                Label(if (count == 0) "执行过程" else "执行过程 · $count 次操作",
                    12f, V2Colors.ink(.52f), modifier = Modifier.weight(1f))
                Density.entries.forEach { option ->
                    val selected = density == option
                    Label(option.label, 12f, if (selected) V2Colors.cyan700 else V2Colors.ink(.5f),
                        modifier = Modifier.clickable(role = Role.Button) {
                            density = option
                            prefs.edit().putString("density", option.name).apply()
                            onInspect()
                        }.padding(horizontal = 9.dp, vertical = 10.dp))
                }
            }
        }
        if (density == Density.FULL) {
            StreamTimeline(rows, errorLines, currentStageId, live = live, foldCompleted = false,
                onOpenUrl = onOpenUrl, onSend = onSend, onInspect = onInspect)
        } else {
            phases.forEach { phase ->
                key(runId, phase.id) {
                    val text = phase.message
                    if (text != null) {
                        StreamStageContent(text, text.id == currentStageId, onOpenUrl, onSend, onInspect)
                    } else {
                        PhaseRow(phase, live, density == Density.MINIMAL, onInspect)
                    }
                }
            }
            errorLines.forEach { StreamErrorRow(it) }
        }
    }
}

@Composable
private fun PhaseRow(phase: WorkPhase, live: Boolean, minimal: Boolean, onInspect: () -> Unit) {
    var expanded by rememberSaveable(phase.id) { mutableStateOf(false) }
    val current = phase.running.lastOrNull()?.takeIf { live }
    val thinking = live && phase.thoughts.any { it.active }
    val active = current != null || thinking
    val now = rememberTicker(active)
    val elapsed = phase.elapsed(now)
    val label = when {
        minimal && phase.tools.isNotEmpty() -> "${phase.tools.size} 次操作"
        minimal -> "思考"
        else -> phase.summary.ifBlank { "执行过程" }
    }
    Column(Modifier.fillMaxWidth()) {
        Column(Modifier.fillMaxWidth().testTag("phase-${phase.id}").clickable(role = Role.Button) {
            expanded = !expanded
            if (expanded) onInspect()
        }.padding(vertical = 8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Label(if (expanded) "⌄  " else "›  ", 15f, V2Colors.ink(.48f))
                Label(label, 12.5f, V2Colors.ink(.62f), modifier = Modifier.weight(1f), maxLines = 2)
                if (elapsed >= 1000L) Label(formatStreamElapsed(elapsed), 11f, V2Colors.ink(.44f))
            }
            if (active && !expanded) {
                val activity = if (current == null) "正在思考…" else {
                    val target = current.paths.firstOrNull()?.substringAfterLast('/')
                        ?: current.detail.lineSequence().firstOrNull()?.trim().orEmpty().ifBlank { current.name }
                    val verb = when (current.activity()) {
                        "命令" -> "运行"
                        "工具调用" -> "调用 ${current.name}"
                        else -> current.activity()
                    }
                    val parallel = if (phase.running.size > 1) " · ${phase.running.size} 项并行" else ""
                    "正在$verb$parallel" + if (minimal || target == current.name && verb.contains(target)) "" else "  $target"
                }
                Label(activity, 12.5f, V2Colors.cyan700,
                    modifier = Modifier.padding(start = 13.dp, top = 4.dp), maxLines = 1)
            }
        }
        if (expanded) {
            phase.stages.forEach { stage ->
                key(stage.id) {
                    when (stage) {
                        is StreamToolGroupStage -> stage.steps.forEach { step ->
                            key(step.id) { ToolStepRow(step, onInspect) }
                        }
                        else -> StreamStageContent(stage, onInspect = onInspect)
                    }
                }
            }
        } else {
            phase.failures.forEach { step ->
                key(step.id) { ToolStepRow(step, onInspect) }
            }
        }
    }
}
