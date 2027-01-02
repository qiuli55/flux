package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.util.UUID
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.data.BotLink
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.FluxResolvedTask
import top.qiuli55.flux.mobile.data.PairedBotTarget

private val followStatusLabels = mapOf(
    "queued" to "已排队",
    "running" to "正在处理",
    "waiting_user" to "需要你确认",
    "verifying" to "正在核对结果",
    "completed" to "已完成",
    "partial" to "部分完成",
    "failed" to "未完成",
    "interrupted" to "已中断",
    "cancelled" to "已停止",
)

@Composable
fun BotFollowDialog(taskId: String, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    val clipboard = LocalClipboardManager.current
    var loading by remember { mutableStateOf(true) }
    var targets by remember { mutableStateOf<List<PairedBotTarget>>(emptyList()) }
    var selected by remember { mutableStateOf<PairedBotTarget?>(null) }
    var previewed by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var revoking by remember { mutableStateOf(false) }
    var copied by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var link by remember { mutableStateOf<BotLink?>(null) }
    val requestId = remember(taskId, selected?.id) { UUID.randomUUID().toString() }

    fun load() {
        scope.launch {
            loading = true
            error = ""
            try {
                targets = FluxEnv.api(FluxEnv.configWithFreshToken()).listBotLinkTargets().filter { it.verified }
            } catch (cause: Exception) {
                targets = emptyList()
                error = cause.message ?: "暂时无法读取 Bot 连接"
            } finally {
                loading = false
            }
        }
    }
    LaunchedEffect(taskId) { load() }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Label("让 Bot 跟进", 18f, weight = FontWeight.SemiBold) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Label("只分享状态、验收计数和定位引用。Bot 不能批准、停止或开始执行。", 12f, V2Colors.ink(.6f))
                when {
                    link != null -> {
                        val created = link!!
                        Label("邀请已创建，请在 ${created.botTarget.alias} 的「连接 Flux 任务」专用界面使用。", 12f)
                        created.invite?.let { invite ->
                            Label(invite, 12f, V2Colors.cyan700)
                            TextButton(onClick = {
                                clipboard.setText(AnnotatedString(invite))
                                copied = true
                            }) {
                                Label(if (copied) "已复制邀请" else "复制邀请", 12f)
                            }
                        }
                    }
                    loading -> Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        CircularProgressIndicator()
                        Label("正在核对已配对的 Bot…", 12f)
                    }
                    targets.isEmpty() -> Label("当前没有已验证的 Bot 连接。请先完成账号和单台设备配对，再回来分享。", 12f, V2Colors.ink(.6f))
                    else -> targets.forEach { target ->
                        Row(
                            Modifier.fillMaxWidth().clickable {
                                if (selected?.id != target.id) {
                                    selected = target
                                    previewed = false
                                    error = ""
                                }
                            }.padding(8.dp),
                        ) {
                            Label(if (selected?.id == target.id) "● ${target.alias}" else "○ ${target.alias}", 13f)
                        }
                    }
                }
                if (selected != null && link == null) {
                    Label("分享内容 · 默认 7 天\n状态与进度计数\n验收通过数与待决定类别\n原任务定位引用", 12f)
                    Label("不包含项目路径、原始对话、文件或凭据。", 11f, V2Colors.ink(.45f))
                }
                if (previewed && link == null) Label("确认向 ${selected?.alias} 分享上述内容？", 12f, V2Colors.cyan700)
                if (error.isNotBlank()) Label(error, 11f, V2Colors.rose)
            }
        },
        confirmButton = {
            when {
                link != null -> TextButton(onClick = onDismiss, enabled = !revoking) { Label("完成", 12f) }
                targets.isEmpty() -> TextButton(onClick = ::load, enabled = !loading) { Label("重新核对", 12f) }
                !previewed -> TextButton(onClick = { previewed = true }, enabled = selected != null) { Label("预览分享内容", 12f) }
                else -> TextButton(onClick = {
                    val target = selected ?: return@TextButton
                    scope.launch {
                        busy = true
                        error = ""
                        copied = false
                        try {
                            link = FluxEnv.api(FluxEnv.configWithFreshToken()).createBotLink(taskId, target.id, requestId)
                        } catch (cause: Exception) {
                            error = cause.message ?: "邀请创建失败，请重试"
                        } finally {
                            busy = false
                        }
                    }
                }, enabled = !busy) { Label(if (busy) "正在创建…" else "确认并创建邀请", 12f) }
            }
        },
        dismissButton = {
            val created = link
            if (created != null) {
                TextButton(
                    enabled = !revoking,
                    onClick = {
                        scope.launch {
                            revoking = true
                            error = ""
                            try {
                                FluxEnv.api(FluxEnv.configWithFreshToken()).deleteBotLink(created.linkRef)
                                onDismiss()
                            } catch (cause: Exception) {
                                error = cause.message ?: "撤销分享失败，请重试"
                            } finally {
                                revoking = false
                            }
                        }
                    },
                ) { Label(if (revoking) "正在撤销…" else "撤销这次分享", 12f, V2Colors.rose) }
            } else {
                TextButton(onClick = onDismiss) { Label("取消", 12f) }
            }
        },
    )
}

@Composable
fun FluxWorkOpenScreen(openRef: String, onBack: () -> Unit, onResolved: (String) -> Unit) {
    var loading by remember(openRef) { mutableStateOf(true) }
    var task by remember(openRef) { mutableStateOf<FluxResolvedTask?>(null) }
    var error by remember(openRef) { mutableStateOf("") }
    LaunchedEffect(openRef) {
        try {
            val resolved = FluxEnv.api(FluxEnv.configWithFreshToken()).resolveBotLink(openRef)
            task = resolved
            onResolved(resolved.taskId)
        } catch (cause: Exception) {
            error = cause.message ?: "定位码不可用"
        } finally {
            loading = false
        }
    }
    Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        TextButton(onClick = onBack) { Label("返回", 13f) }
        Label(task?.title ?: "来自 Flux Bot 的任务", 22f, weight = FontWeight.SemiBold)
        if (loading) Label("正在核对任务与当前账号…", 12f)
        if (error.isNotBlank()) Label("这个定位码不可用、已过期，或不属于当前账号。\n$error", 12f, V2Colors.rose)
        task?.let {
            GlassCard(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp)) {
                Label(it.summary ?: "原任务已找到。这里仅展示分享的状态与验收事实。", 13f)
                Label("状态 ${followStatusLabels[it.status] ?: "状态待核实"}", 12f)
                it.checks?.let { checks -> Label("验收 ${checks.passed} / ${checks.total} 项通过", 12f) }
                Label("定位预览不会应用变更、批准、取消或启动执行。", 11f, V2Colors.ink(.45f))
            }
        }
    }
}
