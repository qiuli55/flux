package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.WakeStatus
import kotlinx.coroutines.launch

@Composable
internal fun ConversationWakeDialog(id: String, assistant: Boolean, close: () -> Unit) {
    val scope = rememberCoroutineScope()
    var info by remember(id) { mutableStateOf<WakeStatus?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var analyze by remember { mutableStateOf(false) }
    var local by remember { mutableStateOf(false) }
    suspend fun update(enable: Boolean? = null, rotate: Boolean = false) {
        busy = true
        error = ""
        try {
            val api = FluxEnv.api(FluxEnv.configWithFreshToken())
            val result = if (enable == null) api.wakeStatus(id) else api.changeWake(id, enable, local, rotate, analyze)
            info = result
            local = result.fileSignal
            analyze = result.analyzeEvents
            error = if (!result.supported) "此对话暂不支持后台唤醒" else result.error
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            error = e.message ?: "请检查设备连接及后端版本"
        } finally {
            busy = false
        }
    }
    LaunchedEffect(id) { update() }
    AlertDialog(
        onDismissRequest = { if (!busy) close() },
        title = { Text(if (assistant) "主动跟进" else "后台唤醒") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(if (assistant) "仅跟进由本助理派发的工作。开启后可提醒待审批、长时间未更新和每日待办。"
                     else "监控脚本需主动回调。收到信号后会自动在原对话执行，沿用当前模型与权限，可能产生费用。运行时排队，停止后关闭。")
                if (busy) LinearProgressIndicator()
                if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
                info?.takeIf { it.supported }?.let { value ->
                    if (value.enabled) {
                        Text("已开启 · 已触发 ${value.count} 次")
                        SelectionContainer { Text("POST /api/v1/tasks/$id/wake/events") }
                        Text("请求头使用 Authorization: Bearer <令牌>，每次事件使用唯一的 Idempotency-Key。请通过可信 HTTPS 地址发送。")
                        value.token?.let { secret ->
                            Text("令牌只显示一次，请妥善保存，勿粘贴到对话。")
                            SelectionContainer { Text(secret) }
                        }
                        if (value.fileSignal) SelectionContainer { Text("工作区信号文件 · ${value.signal}") }
                        if (value.token == null) TextButton(enabled = !busy, onClick = { scope.launch { update(true, true) } }) {
                            Text("重置令牌并停用旧令牌")
                        }
                    } else if (assistant) {
                        Row {
                            Checkbox(checked = analyze, onCheckedChange = { analyze = it })
                            Text("收到派单结果或 Webhook 时使用助理模型分析，可能产生费用。关闭时仅刷新任务汇总。")
                        }
                    } else {
                        Row {
                            Checkbox(checked = local, onCheckedChange = { local = it })
                            Text("也允许本机脚本更新专属文件来唤醒")
                        }
                    }
                }
            }
        },
        confirmButton = {
            info?.takeIf { it.supported }?.let { value ->
                TextButton(enabled = !busy, onClick = { scope.launch { update(!value.enabled) } }) {
                    Text(if (value.enabled) "关闭监听" else "开启")
                }
            }
        },
        dismissButton = { TextButton(enabled = !busy, onClick = close) { Text("完成") } },
    )
}
