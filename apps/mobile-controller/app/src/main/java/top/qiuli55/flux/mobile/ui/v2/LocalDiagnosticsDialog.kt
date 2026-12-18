package top.qiuli55.flux.mobile.ui.v2

import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
internal fun LocalDiagnosticsDialog(close: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var body by remember { mutableStateOf<String?>(null) }
    var status by remember { mutableStateOf("正在读取…") }
    var busy by remember { mutableStateOf(true) }
    fun report() = File(context.noBackupFilesDir, "last-crash.txt")

    LaunchedEffect(Unit) {
        val result = withContext(Dispatchers.IO) {
            runCatching { report().takeIf { it.isFile }?.readText() }
        }
        body = result.getOrNull()
        status = if (result.isFailure) "读取失败" else "暂无崩溃记录"
        busy = false
    }
    val export = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("text/plain")
    ) { uri ->
        val snapshot = body
        if (uri != null && snapshot != null) {
            busy = true
            scope.launch {
                val ok = withContext(Dispatchers.IO) {
                    runCatching {
                        checkNotNull(context.contentResolver.openOutputStream(uri)).use {
                            it.write(snapshot.toByteArray())
                        }
                    }.isSuccess
                }
                busy = false
                Toast.makeText(context, if (ok) "已导出" else "导出失败", Toast.LENGTH_SHORT).show()
            }
        }
    }
    AlertDialog(
        onDismissRequest = { if (!busy) close() },
        title = { Text("诊断与日志") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text("最近一次崩溃仅保存在本机，包含版本、系统 API、应用阶段和部分调用栈。导出前请检查内容。")
                Text(body ?: status)
            }
        },
        confirmButton = {
            TextButton(enabled = !busy, onClick = close) { Text("关闭") }
        },
        dismissButton = {
            TextButton(enabled = !busy && body != null, onClick = {
                runCatching { export.launch("flux-crash.txt") }.onFailure {
                    Toast.makeText(context, "无法打开文件选择器", Toast.LENGTH_SHORT).show()
                }
            }) { Text("导出") }
            TextButton(enabled = !busy && body != null, onClick = {
                busy = true
                scope.launch {
                    val cleared = withContext(Dispatchers.IO) {
                        runCatching {
                            val file = report()
                            val temp = File(file.parentFile, file.name + ".tmp")
                            (!temp.exists() || temp.delete()) && (!file.exists() || file.delete())
                        }.getOrDefault(false)
                    }
                    busy = false
                    if (cleared) {
                        body = null
                        status = "已清除"
                    } else {
                        Toast.makeText(context, "清除失败", Toast.LENGTH_SHORT).show()
                    }
                }
            }) { Text("清除") }
        },
    )
}
