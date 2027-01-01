package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.slideInHorizontally
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.automirrored.outlined.FormatListBulleted
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material3.Surface
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import top.qiuli55.flux.mobile.data.TaskRunSummary
import top.qiuli55.flux.mobile.data.canChange

@Composable
internal fun ConversationWorkButton(count: Int, onOpen: () -> Unit) {
    Box {
        RoundIconButton(
            Icons.AutoMirrored.Outlined.FormatListBulleted, onOpen, Modifier.testTag("chat_work_open"),
            size = 34.dp, iconSize = 18.dp,
            contentDescription = if (count == 0) "对话任务" else "对话任务，$count 项待处理",
        )
        if (count > 0) {
            Box(
                Modifier.align(Alignment.TopEnd).padding(top = 2.dp, end = 1.dp)
                    .background(V2Colors.accent, CircleShape).size(18.dp),
                contentAlignment = Alignment.Center,
            ) {
                Label(if (count > 9) "9+" else count.toString(), 10f, V2Colors.actionInk, FontWeight.SemiBold, maxLines = 1)
            }
        }
    }
}

@Composable
internal fun ConversationWorkPanel(
    work: ConversationWork,
    busy: Boolean,
    stoppingRunId: String?,
    onDismiss: () -> Unit,
    onRefresh: () -> Unit,
    onReview: (ReviewedWork) -> Unit,
    onOpenTrace: (String) -> Unit,
    onOpenTask: (String) -> Unit,
) {
    val reduceMotion = LocalReduceMotion.current
    Dialog(onDismissRequest = onDismiss, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.CenterEnd) {
            Box(Modifier.fillMaxSize().clickable(onClickLabel = "收起任务栏", onClick = onDismiss))
            var visible by remember { mutableStateOf(reduceMotion) }
            LaunchedEffect(Unit) { visible = true }
            AnimatedVisibility(
                visible = visible,
                enter = slideInHorizontally(tween(185)) { it },
            ) {
                ConversationWorkContent(work, busy, stoppingRunId, onDismiss, onRefresh, onReview, onOpenTrace, onOpenTask)
            }
        }
    }
}

@Composable
internal fun ConversationWorkContent(
    work: ConversationWork,
    busy: Boolean,
    stoppingRunId: String?,
    onDismiss: () -> Unit,
    onRefresh: () -> Unit,
    onReview: (ReviewedWork) -> Unit,
    onOpenTrace: (String) -> Unit,
    onOpenTask: (String) -> Unit,
) {
    Surface(
        modifier = Modifier.fillMaxHeight().widthIn(max = 422.dp).fillMaxWidth(.9f)
            .testTag("chat_work_panel").semantics { paneTitle = "对话任务" },
        color = V2Colors.bg, shape = RoundedCornerShape(topStart = 22.dp, bottomStart = 22.dp),
    ) {
        Column {
            Row(
                Modifier.fillMaxWidth().padding(start = 20.dp, end = 8.dp, top = 10.dp, bottom = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Label("对话任务", 18f, weight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                RoundIconButton(Icons.Outlined.Refresh, onRefresh, contentDescription = "刷新对话任务")
                RoundIconButton(Icons.Outlined.Close, onDismiss, contentDescription = "关闭对话任务")
            }
            LazyColumn(
                Modifier.fillMaxSize().testTag("chat_work_rows"),
                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, bottom = 28.dp),
                verticalArrangement = Arrangement.spacedBy(9.dp),
            ) {
                val own = work.task
                if (own.origin != "assistant" && !own.isFinishedForPanel()) {
                    item("current") {
                        WorkSection("当前任务")
                        val label = own.description.trim().take(96).ifBlank { "当前对话" }
                        val status = when {
                            stoppingRunId != null && stoppingRunId == own.runId -> "正在停止"
                            own.status != "running" -> workStatus(own.status)
                            else -> workStatus(work.current?.status ?: own.status)
                        }
                        WorkRow(
                            label, status, work.current?.let(::runDetails),
                            open = work.current?.let { run -> { onOpenTrace(run.runId) } },
                            action = work.target?.let { "停止" }, enabled = !busy,
                            onAction = { work.target?.let { onReview(ReviewedWork.Stop(it, label)) } },
                        )
                    }
                }
                if (work.children.isNotEmpty()) {
                    item("delegated") { WorkSection("助理已委派 · ${work.children.size}") }
                    items(work.children, key = { "child:" + it.id }) { entry ->
                        val target = top.qiuli55.flux.mobile.data.RunTarget.running(entry.task)
                        val status = when {
                            target != null && stoppingRunId == target.runId -> "正在停止"
                            entry.task == null -> "打开查看"
                            else -> workStatus(entry.task.status)
                        }
                        WorkRow(
                            entry.label, status, entry.task?.model, "去对话", { onOpenTask(entry.id) },
                            action = target?.let { "停止" }, enabled = !busy,
                            onAction = { if (target != null) onReview(ReviewedWork.Stop(target, entry.label)) },
                        )
                    }
                }
                if (work.visibleQueue.isNotEmpty() || work.resumable) {
                    item("up-next") {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            WorkSection("等待处理", Modifier.weight(1f))
                            if (work.resumable) TextButton(
                                enabled = !busy, onClick = { onReview(ReviewedWork.Resume(work.queue, own.runId)) },
                            ) { Label("恢复队列", 13f, V2Colors.accent) }
                        }
                    }
                    items(work.visibleQueue, key = { "queued:" + it.seq }) { item ->
                        val label = work.queueLabel(item)
                        WorkRow(
                            label, item.waitLabel(), action = "撤回".takeIf { work.queue.canChange(item.seq, own) },
                            enabled = !busy, onAction = { onReview(ReviewedWork.Withdraw(item, label)) },
                        )
                    }
                }
                if (work.history.isNotEmpty()) {
                    item("recent") { WorkSection("最近运行") }
                    items(work.history, key = { "run:" + it.runId }) { run ->
                        val status = workStatus(run.status)
                        val time = run.startedAt?.let(::clockLabel)?.takeIf(String::isNotBlank)
                        WorkRow(
                            label = listOfNotNull(time, run.durationMs?.let(::formatRunDuration)).joinToString(" · ")
                                .ifBlank { "查看运行记录" },
                            status = status, details = runDetails(run), open = { onOpenTrace(run.runId) },
                        )
                    }
                }
                if (!work.showButton) item { WorkSection("这段对话暂时没有任务") }
            }
        }
    }
}

private fun top.qiuli55.flux.mobile.data.Task.isFinishedForPanel() =
    status in setOf("completed", "cancelled", "canceled", "interrupted", "failed", "timeout")

private fun runDetails(run: TaskRunSummary) = buildList {
    if (run.commands > 0) add("命令 ${run.commands}")
    if (run.filesRead > 0) add("读取 ${run.filesRead}")
    if (run.filesChanged > 0) add("改动 ${run.filesChanged}")
}.joinToString(" · ")

@Composable
private fun WorkSection(title: String, modifier: Modifier = Modifier) {
    Label(title, 12f, V2Colors.ink(.65f), FontWeight.Medium, modifier.padding(start = 3.dp, top = 10.dp, bottom = 6.dp))
}

@Composable
private fun WorkRow(
    label: String,
    status: String,
    details: String? = null,
    openLabel: String = "查看过程",
    open: (() -> Unit)? = null,
    action: String? = null,
    enabled: Boolean = true,
    onAction: () -> Unit = {},
) {
    val shape = RoundedCornerShape(16.dp)
    val tone = when (status) {
        "已完成" -> V2Colors.emerald
        "执行失败", "已超时", "已中断" -> V2Colors.rose
        "已停止", "已暂停" -> V2Colors.ink(.60f)
        else -> V2Colors.accent
    }
    Column(
        Modifier.fillMaxWidth().background(V2Colors.surface, shape).border(1.dp, V2Colors.lineSoft, shape)
            .padding(start = 13.dp, end = 13.dp, top = 12.dp, bottom = if (action == null && open == null) 14.dp else 3.dp),
    ) {
        Label(status, 12f, tone, FontWeight.SemiBold)
        Label(label, 14f, weight = FontWeight.Medium, modifier = Modifier.padding(top = 4.dp), maxLines = 3)
        if (!details.isNullOrBlank()) Label(details, 12f, V2Colors.ink(.65f), modifier = Modifier.padding(top = 3.dp), maxLines = 2)
        if (open != null || action != null) Row(
            Modifier.fillMaxWidth().heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = if (open != null) Arrangement.SpaceBetween else Arrangement.End,
        ) {
            if (open != null) TextButton(onClick = open) { Label(openLabel, 13f, V2Colors.accent) }
            if (action != null) TextButton(onClick = onAction, enabled = enabled) {
                Label(action, 13f, if (enabled) V2Colors.rose else V2Colors.ink(.45f))
            }
        }
    }
}
