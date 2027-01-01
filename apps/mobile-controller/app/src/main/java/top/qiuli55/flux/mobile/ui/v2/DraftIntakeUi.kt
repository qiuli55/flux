package top.qiuli55.flux.mobile.ui.v2

import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.text.BreakIterator
import kotlinx.coroutines.delay

/** Route changes may render two chats during the transition. Only the active key can accept. */
@Composable
internal fun BindDraftInbox(boot: V2Boot, account: String, node: String, target: String?, home: Boolean) {
    val inbox = LocalDraftInbox.current ?: return
    val offer = inbox.pending
    val context = LocalContext.current
    SideEffect {
        if (boot == V2Boot.READY) {
            inbox.route(account, node, target)
        } else if (boot != V2Boot.LOADING) {
            inbox.clearSession()
            if (offer != null) {
                Toast.makeText(context, "请先连接设备，再重新分享", Toast.LENGTH_SHORT).show()
            }
        }
    }
    LaunchedEffect(offer) {
        if (offer != null) {
            delay(inbox.remaining(offer))
            inbox.discard(offer)
        }
    }
    LaunchedEffect(offer, boot, target, home) {
        if (offer != null && offer === inbox.pending && boot == V2Boot.READY && target == null && !home) {
            Toast.makeText(context, "已收到分享，回到「对话」选择要加入的草稿", Toast.LENGTH_LONG).show()
        }
    }
}

@Composable
internal fun SharedTextBanner(offer: SharedText, onNew: () -> Unit, onDiscard: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 6.dp)
            .background(V2Colors.accent.copy(alpha = .08f), RoundedCornerShape(16.dp))
            .padding(start = 12.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Label("选择对话加入草稿", 13f, V2Colors.ink, FontWeight.Medium)
            Label(offer.text, 12f, V2Colors.ink(.65f), maxLines = 1)
        }
        TextButton(onClick = onNew) { Label("新建", 13f, V2Colors.accent) }
        TextButton(onClick = onDiscard) { Label("取消", 13f, V2Colors.ink(.72f)) }
    }
}

@Composable
internal fun SharedTextPreview(
    draftKey: String?,
    chat: V2ChatState,
    draft: String,
    editable: Boolean,
    onEdit: (String) -> Unit,
) {
    val inbox = LocalDraftInbox.current ?: return
    val offer = inbox.forDraft(draftKey) ?: return
    val fits = appendDraftText(draft, offer.text) != null
    val dismiss = { inbox.discard(offer) }
    key(offer) {
        AlertDialog(
            onDismissRequest = dismiss,
            containerColor = V2Colors.surface,
            title = {
                val action = if (offer.fromCard) "卡片建议" else "分享至"
                Label("${action}「${chat.title.ifBlank { "新对话" }}」", 16f, V2Colors.ink, FontWeight.SemiBold, maxLines = 2)
            },
            text = {
                Column(
                    Modifier.fillMaxWidth().heightIn(max = 320.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    val destination = listOf(chat.device, chat.model).filter { it.isNotBlank() }
                    if (destination.isNotEmpty()) {
                        Label(destination.joinToString(" · "), 12f, V2Colors.ink(.65f), maxLines = 2)
                    }
                    val hint = when {
                        !editable -> "当前对话暂不可编辑"
                        !fits -> "加入后超过 8000 字，请先缩短文字"
                        draft.isEmpty() -> "仅加入输入框，由你确认发送"
                        else -> "会追加到已有草稿，不会自动发送"
                    }
                    Label(hint, 12.5f, if (editable && fits) V2Colors.ink(.70f) else V2Colors.rose)
                    // Deliberately no markdown, rich cards, URL handlers or network previews.
                    Label(offer.text, 14f, V2Colors.ink)
                }
            },
            confirmButton = {
                TextButton(
                    modifier = Modifier.testTag("shared_text_accept"),
                    enabled = editable && fits,
                    onClick = {
                        if (editable) inbox.consume(offer, draftKey, draft)?.let(onEdit)
                    },
                ) { Label("加入草稿", 14f, V2Colors.accent.copy(alpha = if (editable && fits) 1f else .45f)) }
            },
            dismissButton = {
                TextButton(onClick = dismiss) { Label("取消", 14f, V2Colors.ink(.72f)) }
            },
        )
    }
}

// Emphasize only the changed part. The source String remains the sole insertion
// value. Extend the highlight to whole characters, including combining marks.
internal fun dictationDifference(text: String, other: String): IntRange? {
    val start = text.commonPrefixWith(other).length
    val end = text.length - text.commonSuffixWith(other).length.coerceAtMost(minOf(text.length, other.length) - start)
    if (start == end) return null
    val boundaries = BreakIterator.getCharacterInstance().apply { setText(text) }
    val from = if (boundaries.isBoundary(start)) start else boundaries.preceding(start)
    val to = if (boundaries.isBoundary(end)) end else boundaries.following(end)
    return from until to
}

@Composable
private fun DictationCandidate(text: String, options: List<String>, highlights: List<IntRange>?) {
    val accent = V2Colors.accent
    val body = remember(text, options, highlights, accent) {
        buildAnnotatedString {
            append(text)
            val different = SpanStyle(color = accent, fontWeight = FontWeight.SemiBold)
            val comparisons = if (text == options.first()) options.drop(1) else options.take(1)
            val ranges = highlights ?: comparisons.mapNotNull { dictationDifference(text, it) }
            for (range in ranges) addStyle(different, range.first, range.last + 1)
        }
    }
    Text(body, color = V2Colors.ink, fontSize = 15.sp, lineHeight = 22.5.sp)
}

@Composable
private fun DictationChoices(offer: DictationResult, choose: (String) -> Unit) {
    val corrected = offer.suggestion
    @Composable
    fun Choice(text: String, ranges: List<IntRange>? = null, suggested: Boolean = false) {
        val color = if (suggested) V2Colors.accent.copy(alpha = .08f) else V2Colors.ink(.05f)
        Column(
            Modifier.fillMaxWidth().background(color, RoundedCornerShape(14.dp))
                .clickable(onClickLabel = "加入草稿") { choose(text) }.padding(14.dp),
        ) {
            DictationCandidate(text, offer.candidates, ranges)
        }
    }
    if (corrected != null) {
        Label("建议写法", 12.5f, V2Colors.accent, FontWeight.Medium)
        Choice(corrected.text, corrected.changes.map { it.spelling }, suggested = true)
        Label("系统听写", 12.5f, V2Colors.ink(.68f))
    }
    offer.candidates.forEachIndexed { index, text ->
        if (corrected?.text != text) {
            val ranges = if (index == 0) corrected?.changes?.map { it.heard } else null
            Choice(text, ranges)
        }
    }
}

@Composable
internal fun rememberDictate(
    draftKey: String?,
    draft: String,
    editable: Boolean,
    onAppend: (before: String, after: String) -> Unit,
): (() -> Unit)? {
    val context = LocalContext.current
    val inbox = LocalDraftInbox.current
    val profile = LocalDictationProfile.current
    val options = profile?.options ?: DictationOptions()
    val contract = remember(options) {
        val words = if (options.terms.isEmpty()) DictationLexicon.standard else DictationLexicon(options.terms)
        SystemDictation(words, options.switchLanguages)
    }
    val token = remember(draftKey, editable, inbox?.routeToken, profile) { Any() }
    // Never let an old result claim a later launch, even after going away and back to this chat.
    var waitingFor by remember { mutableStateOf<Any?>(null) }
    var review by remember(token, inbox?.pending) { mutableStateOf<DictationResult?>(null) }
    fun current() = editable && !draftKey.isNullOrBlank() &&
        (inbox == null || (inbox.isCurrent(draftKey) && inbox.pending == null))
    fun append(text: String) {
        if (!current()) return
        val next = appendDraftText(draft, text)
        if (next == null) {
            Toast.makeText(context, "语音转写后文字过长，原草稿已保留", Toast.LENGTH_SHORT).show()
        } else {
            onAppend(draft, next)
        }
    }
    val launcher = rememberLauncherForActivityResult(contract) { result ->
        val active = waitingFor === token && current()
        waitingFor = null
        if (active && result != null) {
            if (result.review) review = result else append(result.candidates.first())
        }
    }
    val launch = {
        if (waitingFor == null && current()) {
            waitingFor = token
            try {
                launcher.launch(Unit)
            } catch (_: RuntimeException) {
                waitingFor = null
                Toast.makeText(context, "系统语音识别不可用，可使用输入法的语音键", Toast.LENGTH_LONG).show()
            }
        }
    }
    review?.takeIf { current() }?.let { offer ->
        AlertDialog(
            onDismissRequest = { review = null },
            containerColor = V2Colors.surface,
            title = { Label("点选一句加入草稿", 16f, V2Colors.ink, FontWeight.SemiBold) },
            text = {
                Column(
                    Modifier.fillMaxWidth().heightIn(max = 320.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    DictationChoices(offer) { text ->
                        if (review === offer) {
                            review = null
                            append(text)
                        }
                    }
                }
            },
            dismissButton = {
                TextButton(onClick = { review = null }) { Label("取消", 14f, V2Colors.ink(.72f)) }
            },
            confirmButton = {
                TextButton(onClick = {
                    if (review === offer) {
                        review = null
                        launch()
                    }
                }) { Label("重新说", 14f, V2Colors.accent) }
            },
        )
    }
    return launch.takeIf { current() && waitingFor == null && review == null }
}
