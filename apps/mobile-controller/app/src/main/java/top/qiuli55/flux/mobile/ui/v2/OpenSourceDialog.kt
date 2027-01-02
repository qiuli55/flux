package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxTextButton
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

private val notices = mapOf(
    "Flux · MIT" to "licenses/Flux-MIT.txt",
    "Android 依赖清单" to "licenses/Android-dependencies.txt",
    "Android 依赖 · Apache 2.0" to "licenses/Apache-2.0.txt",
    "Protobuf · BSD 三条款" to "licenses/protobuf-BSD-3-Clause.txt",
    "Noto Serif CJK SC · OFL 1.1" to "licenses/noto-serif-sc-OFL.txt",
    "Agent 图标来源" to "AGENT_ICONS_ATTRIBUTION.md",
    "OpenCode · MIT" to "licenses/opencode-MIT.txt",
)

/** 登录前也可直接阅读安装包中的文本，不需要打开外部网页。 */
@Composable
internal fun OpenSourceDialog(onClose: () -> Unit) {
    var selection by rememberSaveable { mutableStateOf<String?>(null) }
    val asset = selection?.let { notices[it] }
    val colors = FluxTheme.colors
    // 同一个按钮在列表和正文之间复用，点击时再判断当前层级。
    val back: () -> Unit = {
        if (selection == null) onClose() else selection = null
    }
    AlertDialog(
        onDismissRequest = back,
        containerColor = colors.surface,
        title = { Text(selection ?: "开源许可", style = FluxTheme.type.titleL, color = colors.ink) },
        text = {
            key(asset) {
                Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState())) {
                    if (asset == null) {
                        Text(
                            "Flux 自有代码采用 MIT 许可。第三方组件、字体和图标保留各自的授权条款。",
                            color = colors.secondary,
                            style = FluxTheme.type.caption,
                            modifier = Modifier.padding(bottom = 8.dp),
                        )
                        notices.keys.forEach { title ->
                            Text(
                                title,
                                color = colors.accent,
                                style = FluxTheme.type.body,
                                modifier = Modifier.fillMaxWidth()
                                    .clickable(role = Role.Button) { selection = title }
                                    .padding(vertical = 14.dp),
                            )
                        }
                    } else {
                        val assets = LocalContext.current.assets
                        val body by produceState("正在读取…", assets, asset) {
                            value = withContext(Dispatchers.IO) {
                                try {
                                    assets.open(asset).bufferedReader().use { it.readText() }
                                } catch (_: IOException) {
                                    "无法读取安装包中的许可文件。请返回后重试。"
                                }
                            }
                        }
                        SelectionContainer {
                            Text(body, style = FluxTheme.type.body, color = colors.ink)
                        }
                    }
                }
            }
        },
        confirmButton = { FluxTextButton(if (asset == null) "关闭" else "返回", back) },
    )
}
