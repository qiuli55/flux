package top.qiuli55.flux.mobile.ui.aui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** kbd 的两种规格：菜单里的小号、帮助列表里的中号。 */
enum class AuiKbdSize { SM, MD }

/**
 * affectUI Kbd 的 Compose 版：一个键或一组快捷键的键帽。
 *
 * 命名键会按平台换成 ⌘ / Ctrl 等符号；读屏读完整拼写（"Command K"）。
 * 键帽颜色只有描边和弱底，避免在设置/提示里抢视线。
 */
@Composable
fun AuiKbd(
    keys: List<String>,
    modifier: Modifier = Modifier,
    size: AuiKbdSize = AuiKbdSize.SM,
    mac: Boolean = false,
) {
    val labels = auiKeyLabels(keys, mac)
    if (labels.isEmpty()) return
    val spoken = auiKeySpoken(keys, mac)
    Row(
        modifier = modifier.semantics(mergeDescendants = true) { contentDescription = spoken },
        horizontalArrangement = Arrangement.spacedBy(3.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        labels.forEach { label ->
            Text(
                text = label,
                style = auiMonoStyle(
                    FluxTheme.type.micro,
                    if (size == AuiKbdSize.MD) 12.sp else 10.5.sp,
                ),
                color = auiInk(.72f),
                maxLines = 1,
                modifier = Modifier
                    .clip(RoundedCornerShape(5.dp))
                    .background(FluxTheme.colors.subtle)
                    .border(1.dp, FluxTheme.colors.line, RoundedCornerShape(5.dp))
                    .padding(
                        horizontal = if (size == AuiKbdSize.MD) 7.dp else 5.dp,
                        vertical = if (size == AuiKbdSize.MD) 2.dp else 1.dp,
                    ),
            )
        }
    }
}

/** 键名 → 平台符号；未命名的键原样显示。 */
internal fun auiKeyLabels(keys: List<String>, mac: Boolean): List<String> = keys
    .map { it.trim() }
    .filter { it.isNotEmpty() }
    .map { key ->
        val lower = key.lowercase()
        when {
            lower == "mod" -> if (mac) "⌘" else "Ctrl"
            lower == "cmd" || lower == "command" -> "⌘"
            lower == "ctrl" || lower == "control" -> if (mac) "⌃" else "Ctrl"
            lower == "alt" || lower == "option" -> if (mac) "⌥" else "Alt"
            lower == "shift" -> if (mac) "⇧" else "Shift"
            lower == "enter" || lower == "return" -> if (mac) "↵" else "Enter"
            lower == "esc" || lower == "escape" -> "Esc"
            lower == "tab" -> if (mac) "⇥" else "Tab"
            lower == "space" -> "Space"
            lower == "backspace" -> if (mac) "⌫" else "Backspace"
            lower == "delete" || lower == "del" -> if (mac) "⌦" else "Delete"
            lower == "up" -> "↑"
            lower == "down" -> "↓"
            lower == "left" -> "←"
            lower == "right" -> "→"
            lower == "pageup" || lower == "page_up" -> if (mac) "⇞" else "PgUp"
            lower == "pagedown" || lower == "page_down" -> if (mac) "⇟" else "PgDn"
            lower == "home" -> "Home"
            lower == "end" -> "End"
            else -> key
        }
    }

/** 读屏拼写：符号换成单词，避免念出「command 符号」。 */
internal fun auiKeySpoken(keys: List<String>, mac: Boolean): String = keys
    .map { it.trim() }
    .filter { it.isNotEmpty() }
    .joinToString(" ") { key ->
        val lower = key.lowercase()
        when {
            lower == "mod" -> if (mac) "Command" else "Control"
            lower == "cmd" || lower == "command" -> "Command"
            lower == "ctrl" || lower == "control" -> "Control"
            lower == "alt" || lower == "option" -> "Option"
            lower == "shift" -> "Shift"
            lower == "enter" || lower == "return" -> "Enter"
            lower == "esc" || lower == "escape" -> "Escape"
            lower == "tab" -> "Tab"
            lower == "space" -> "Space"
            lower == "backspace" -> "Backspace"
            lower == "delete" || lower == "del" -> "Delete"
            lower == "up" -> "Up"
            lower == "down" -> "Down"
            lower == "left" -> "Left"
            lower == "right" -> "Right"
            lower == "pageup" || lower == "page_up" -> "Page Up"
            lower == "pagedown" || lower == "page_down" -> "Page Down"
            lower == "home" -> "Home"
            lower == "end" -> "End"
            else -> key
        }
    }
