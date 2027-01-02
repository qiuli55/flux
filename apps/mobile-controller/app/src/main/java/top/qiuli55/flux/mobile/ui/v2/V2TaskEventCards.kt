package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material3.Icon
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.data.Change
import top.qiuli55.flux.mobile.data.ChangeVerification
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.TaskRunSummary

internal enum class ProposalResult {
    VERIFIED, BLOCKED, FAILED, FAILED_RESTORED, ROLLBACK_INCOMPLETE, ROLLED_BACK,
}

internal data class ProposalResultCardData(
    val id: String,
    val result: ProposalResult,
    val fileCount: Int,
    val verification: ChangeVerification?,
    val repairId: String?,
)

/** Only workspace records can create receipts. The endpoint returns records oldest first. */
internal fun proposalResultCards(task: Task, changes: List<Change>): List<ProposalResultCardData> {
    val scoped = changes.filter {
        it.id.isNotBlank() && it.taskId == task.id && it.projectId == task.projectId
    }
    val newestForFile = scoped.associateBy { it.filePath }
    return scoped.asReversed()
        .mapNotNull { change -> change.proposalResult()?.let { change to it } }
        .groupBy { (change, result) -> (change.verification?.batchId ?: change.id) to result }
        .entries.take(2)
        .asReversed()
        .map { (key, batch) ->
            val (batchId, result) = key
            val repairId = batch.first().first.id.takeIf {
                result == ProposalResult.FAILED_RESTORED &&
                    batch.all { (change) -> newestForFile[change.filePath]?.id == change.id }
            }
            ProposalResultCardData(
                id = "$batchId-${result.name}",
                result = result,
                fileCount = batch.map { it.first.filePath }.distinct().size,
                verification = batch.first().first.verification,
                repairId = repairId,
            )
        }
}

private fun Change.proposalResult(): ProposalResult? = when {
    status == "rolled_back" -> ProposalResult.ROLLED_BACK
    status == "failed" && verification?.rollback == "incomplete" -> ProposalResult.ROLLBACK_INCOMPLETE
    status == "failed" && verification?.rollback == "restored" -> ProposalResult.FAILED_RESTORED
    status == "failed" -> ProposalResult.FAILED
    status == "accepted" && verification?.status == "blocked" -> ProposalResult.BLOCKED
    status == "applied" && verification?.status == "passed" -> ProposalResult.VERIFIED
    else -> null
}

@Composable
internal fun ProposalResultCard(
    card: ProposalResultCardData,
    onOpenChanges: (() -> Unit)?,
    onRepair: (() -> Unit)?,
    repairEnabled: Boolean,
    repairing: Boolean,
) {
    val (title, summary) = when (card.result) {
        ProposalResult.VERIFIED -> "验证通过" to "已应用 ${card.fileCount} 个文件的改动。"
        ProposalResult.BLOCKED -> "预检未通过" to "未写入文件，可在变更页核对原因。"
        ProposalResult.FAILED -> "应用未成功" to "请在变更页核对文件状态。"
        ProposalResult.FAILED_RESTORED -> "验证失败，已恢复文件" to
            "已撤回 ${card.fileCount} 个文件的本批改动。"
        ProposalResult.ROLLBACK_INCOMPLETE -> "回滚未完成" to "请检查受影响的文件后再继续。"
        ProposalResult.ROLLED_BACK -> "改动已撤回" to "已回滚 ${card.fileCount} 个文件的改动。"
    }
    val tone = when (card.result) {
        ProposalResult.VERIFIED -> V2Colors.emerald700
        ProposalResult.ROLLED_BACK -> V2Colors.ink(.74f)
        ProposalResult.FAILED, ProposalResult.ROLLBACK_INCOMPLETE -> V2Colors.rose
        ProposalResult.BLOCKED, ProposalResult.FAILED_RESTORED -> V2Colors.amber700
    }
    val icon = when (card.result) {
        ProposalResult.VERIFIED -> Icons.Outlined.CheckCircle
        ProposalResult.ROLLED_BACK -> Icons.Outlined.History
        else -> Icons.Outlined.WarningAmber
    }
    val evidence = card.verification
    val showEvidence = card.result != ProposalResult.ROLLED_BACK && evidence != null
    val hasDetails = showEvidence && evidence?.let {
        !it.command.isNullOrBlank() || !it.output.isNullOrBlank() || !it.note.isNullOrBlank()
    } == true
    var expanded by rememberSaveable(card.id) { mutableStateOf(false) }
    val check = when {
        showEvidence && evidence?.timedOut == true -> "验证超时"
        showEvidence && evidence?.exitCode != null -> "退出码 ${evidence.exitCode}"
        else -> null
    }
    Column(resultCardModifier()) {
        Row(
            horizontalArrangement = Arrangement.spacedBy(9.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Icon(
                icon,
                contentDescription = null,
                tint = tone,
                modifier = Modifier.padding(top = 3.dp).size(17.dp),
            )
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Label(title, 14f, tone, FontWeight.SemiBold)
                Label(summary, 13f, V2Colors.ink(.74f))
                check?.let { Label(it, 12f, V2Colors.ink(.64f), mono = true) }
            }
        }
        if (expanded && hasDetails) {
            Column(
                Modifier.padding(top = 8.dp, start = 26.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                evidence?.note?.takeIf { it.isNotBlank() }?.let {
                    Label(it.take(1_000), 12f, V2Colors.ink(.74f))
                }
                evidence?.command?.takeIf { it.isNotBlank() }?.let {
                    Label(it.take(1_000), 12f, V2Colors.ink(.74f), mono = true)
                }
                evidence?.output?.takeIf { it.isNotBlank() }?.let {
                    Label(it.takeLast(4_000), 12f, V2Colors.ink(.74f), maxLines = 20, mono = true)
                    if (evidence.outputTruncated || it.length > 4_000 || it.count { ch -> ch == '\n' } >= 20) {
                        Label("这里只显示部分验证输出。", 11f, V2Colors.ink(.64f))
                    }
                }
            }
        }
        if (hasDetails || onOpenChanges != null || onRepair != null) {
            Column(Modifier.padding(top = 2.dp, start = 18.dp)) {
                if (hasDetails) {
                    ResultCardAction(if (expanded) "收起验证详情" else "查看验证详情") {
                        expanded = !expanded
                    }
                }
                onOpenChanges?.let { ResultCardAction("查看变更", onClick = it) }
                onRepair?.let {
                    ResultCardAction(
                        if (repairing) "正在启动续修…" else "在此对话中续修",
                        enabled = repairEnabled && !repairing,
                        onClick = it,
                    )
                }
            }
        }
    }
}

internal val TaskRunSummary.wasInterrupted: Boolean
    get() = when (status) {
        "failed", "cancelled", "interrupted", "timeout" -> true
        else -> false
    }

@Composable
internal fun InterruptedRunCard(
    run: TaskRunSummary,
    onOpenTrace: () -> Unit,
    onCopy: (() -> Unit)? = null,
) {
    val (title, tone) = when (run.status) {
        "cancelled" -> "执行已取消" to V2Colors.ink(.74f)
        "interrupted" -> "执行已中断" to V2Colors.amber700
        "timeout" -> "执行超时" to V2Colors.amber700
        else -> "执行失败" to V2Colors.rose
    }
    val facts = listOfNotNull(
        run.durationMs?.takeIf { it >= 0 }?.let(::formatRunDuration),
        run.commands.takeIf { it > 0 }?.let { "$it 条命令" },
        run.filesRead.takeIf { it > 0 }?.let { "读取 $it 个文件" },
        run.filesChanged.takeIf { it > 0 }?.let { "修改 $it 个文件" },
    )
    Column(resultCardModifier()) {
        Row(verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.spacedBy(9.dp)) {
            Icon(Icons.Outlined.Info, contentDescription = null, tint = tone, modifier = Modifier.size(17.dp))
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Label(title, 14f, tone, FontWeight.SemiBold)
                if (facts.isNotEmpty()) Label(facts.joinToString(" · "), 12f, V2Colors.ink(.74f))
            }
        }
        ResultCardAction("查看执行详情", onClick = onOpenTrace)
        onCopy?.let { ResultCardAction("复制正文", onClick = it) }
    }
}

@Composable
private fun resultCardModifier(): Modifier {
    val shape = RoundedCornerShape(14.dp)
    return Modifier
        .fillMaxWidth()
        .background(V2Colors.surface, shape)
        .border(1.dp, V2Colors.line, shape)
        .padding(start = 14.dp, end = 14.dp, top = 12.dp, bottom = 6.dp)
}

@Composable
private fun ResultCardAction(text: String, enabled: Boolean = true, onClick: () -> Unit) {
    TextButton(onClick = onClick, enabled = enabled) {
        Label(text, 13f, if (enabled) V2Colors.accent else V2Colors.ink(.4f), FontWeight.SemiBold)
    }
}
