package top.qiuli55.flux.mobile.ui.v2

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalOnBackPressedDispatcherOwner
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.MainActivity

// Only a saved reply is eligible. Leave tools, permissions, attachments, handoffs
// and card instructions out of the selection surface and out of external intents.
internal fun V2Message.canPickText(): Boolean =
    role == V2MessageRole.AGENT && id.isNotBlank() && (kind == "text" || kind == "run_finished") &&
        text.isNotBlank() && text.length <= 64 * 1024 && attachments.isEmpty() &&
        approvalCard == null && secureInputCard == null && widgetCard == null &&
        planCard == null && artifactCard == null && designCard == null

internal fun V2Message.excerptBody(): String? {
    if (!canPickText()) return null
    val visible = RichContentParser.parse(text).mapNotNull { block ->
        when (block) {
            is RichBlock.Paragraph -> block.text
            is RichBlock.Heading -> block.text
            is RichBlock.Link -> block.url
            is RichBlock.Bullets -> block.items.joinToString("\n") { "${it.marker} ${it.text}" }
            is RichBlock.Table -> (listOf(block.header) + block.rows).joinToString("\n") { it.joinToString("\t") }
            is RichBlock.Code -> block.code.takeUnless { RichContentParser.isCardLanguage(block.lang) }
            is RichBlock.Generative -> with(block.card) {
                buildList {
                    add(title)
                    add(subtitle)
                    progress?.let { add("进度 ${it.coerceIn(0, 100)}%") }
                    add(body)
                    items.forEach { item ->
                        add((if (item.done) "✓ " else "• ") + item.label)
                        add(item.detail)
                    }
                    metrics.take(3).forEach { add("${it.label} ${it.value}") }
                }.filter { it.isNotBlank() }.joinToString("\n").ifBlank { null }
            }
        }
    }.joinToString("\n\n")
    return visible.takeIf(String::isNotBlank)
}

// Full copy and quote keep ordinary Markdown (including code fences) verbatim. For
// interactive cards use the same display-only projection as the external chooser.
internal fun V2Message.menuText(): String? {
    if (role != V2MessageRole.AGENT || !text.contains("```")) return text
    val cardFence = text.lineSequence().any { line ->
        val trimmed = line.trimStart()
        trimmed.startsWith("```") && RichContentParser.isCardLanguage(
            trimmed.drop(3).trimStart().takeWhile { !it.isWhitespace() },
        )
    }
    return if (cardFence) excerptBody() else text
}

/** An empty selection never means "everything". Avoid sending half of a UTF-16 surrogate pair. */
internal fun TextFieldValue.selectedExcerpt(): String? {
    val start = selection.min
    val end = selection.max
    if (start >= end || text[start].isLowSurrogate() || text[end - 1].isHighSurrogate()) return null
    return text.substring(start, end).takeIf(String::isNotBlank)
}

internal fun replyShareChooser(context: Context, reviewed: String): Intent? {
    if (reviewed.isBlank() || reviewed.length > MAX_IMPORTED_DRAFT) return null
    val text = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, reviewed)
    return Intent.createChooser(text, "分享所选文字").putExtra(
        Intent.EXTRA_EXCLUDE_COMPONENTS,
        arrayOf(ComponentName(context, MainActivity::class.java)),
    )
}

internal fun launchReplyShare(context: Context, reviewed: String): Boolean {
    val intent = replyShareChooser(context, reviewed) ?: return false
    return try {
        context.startActivity(intent)
        true
    } catch (_: RuntimeException) {
        false
    }
}

@Composable
internal fun ReplyExcerptSheet(
    body: String,
    onDismiss: () -> Unit,
    onCopy: (String) -> Unit,
    onShare: (String) -> Boolean,
) {
    val reader = rememberReplyReading(body)
    // Never persist this second copy in saved instance state.
    var value by remember(body) { mutableStateOf(TextFieldValue(body)) }
    var preview by remember(body) { mutableStateOf<TextFieldValue?>(null) }
    var unavailable by remember(body) { mutableStateOf(false) }
    var launched by remember(body) { mutableStateOf(false) }
    val reviewed = preview?.selectedExcerpt()
    val selected = remember(value) { value.selectedExcerpt() }
    val tooLong = selected != null && selected.length > MAX_IMPORTED_DRAFT
    val speech = if (value.selection.collapsed) body else selected
    val back = {
        val previous = preview
        if (previous != null) {
            value = previous
            preview = null
            unavailable = false
        } else onDismiss()
    }
    if (LocalOnBackPressedDispatcherOwner.current != null) BackHandler(onBack = back)
    SheetFrame(onDismiss = onDismiss, maxHeightFraction = .88f, wrapContent = true) {
        val heading = when {
            reviewed != null -> "分享前确认"
            reader.playing -> if (value.selection.collapsed) "正在朗读全文" else "正在朗读选段"
            else -> "选取文字"
        }
        SheetHeader(heading, onClose = onDismiss)
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 20.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            val hint = when {
                reader.error != null -> reader.error.orEmpty()
                unavailable -> "暂时无法打开分享面板，可返回复制文字"
                reviewed != null -> "请核对下方文字，避免分享密钥或个人信息"
                tooLong -> "选段过长，请缩短后分享，或直接复制"
                selected != null -> "已选 ${selected.codePointCount(0, selected.length)} 个字符"
                else -> "长按并拖动，选取需要的文字"
            }
            Label(hint, 12.5f, if (reader.error == null) V2Colors.ink(.7f) else V2Colors.rose, modifier = Modifier.weight(1f))
            if (reviewed == null) {
                Box(
                    Modifier.heightIn(min = 48.dp).clickable(enabled = reader.playing || speech != null) {
                        if (reader.playing) reader.stop() else if (speech != null) reader.play(speech)
                    }.padding(horizontal = 4.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    val label = when {
                        reader.playing -> "停止朗读"
                        value.selection.collapsed -> "朗读全文"
                        else -> "朗读选段"
                    }
                    Label(label, 13f, if (reader.playing || speech != null) V2Colors.accent else V2Colors.ink(.38f), FontWeight.SemiBold)
                }
                Box(
                    Modifier.heightIn(min = 48.dp).clickable {
                        reader.stop()
                        value = value.copy(selection = TextRange(0, body.length))
                    }.padding(horizontal = 10.dp),
                    contentAlignment = Alignment.Center,
                ) { Label("全选", 13f, V2Colors.accent, FontWeight.SemiBold) }
            }
        }
        val content = Modifier.weight(1f, fill = false).fillMaxWidth().padding(horizontal = 18.dp, vertical = 8.dp)
            .background(V2Colors.ink(.045f), RoundedCornerShape(16.dp)).padding(14.dp)
        if (reviewed == null) {
            BasicTextField(
                value = value,
                onValueChange = { next ->
                    if (preview == null && next.text == body) {
                        if (value.selection != next.selection) reader.stop()
                        value = next
                    }
                },
                readOnly = true,
                modifier = content.heightIn(min = 92.dp).testTag("reply_selection"),
                textStyle = TextStyle(color = V2Colors.ink, fontSize = 15.sp, lineHeight = 24.sp),
            )
        } else {
            Box(content.verticalScroll(rememberScrollState())) {
                Label(reviewed, 15f, V2Colors.ink, modifier = Modifier.testTag("reply_share_preview"))
            }
        }
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (reviewed == null) {
                GhostButton(
                    text = "分享选段", modifier = Modifier.weight(1f), enabled = selected != null && !tooLong,
                    onClick = {
                        if (selected != null && !tooLong && selected == value.selectedExcerpt()) {
                            reader.stop()
                            preview = value
                        }
                    },
                )
                PrimaryButton(
                    text = "复制选段", modifier = Modifier.weight(1f), enabled = selected != null,
                    onClick = {
                        if (selected != null) {
                            onCopy(selected)
                            onDismiss()
                        }
                    },
                )
            } else {
                GhostButton(text = "返回修改", modifier = Modifier.weight(1f), onClick = back)
                PrimaryButton(
                    text = "选择应用", modifier = Modifier.weight(1f), enabled = !launched,
                    onClick = {
                        if (!launched && preview?.selectedExcerpt() == reviewed) {
                            launched = true
                            if (onShare(reviewed)) {
                                onDismiss()
                            } else {
                                launched = false
                                unavailable = true
                            }
                        }
                    },
                )
            }
        }
    }
}
