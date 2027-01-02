package top.qiuli55.flux.mobile.ui.v2

import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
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
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.DialogProperties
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
private fun DictationChoices(offer: DictationResult, originalLabel: String, choose: (String) -> Unit) {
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
        Label(originalLabel, 12.5f, V2Colors.ink(.68f))
    }
    offer.candidates.forEachIndexed { index, text ->
        if (corrected?.text != text) {
            val ranges = if (index == 0) corrected?.changes?.map { it.heard } else null
            Choice(text, ranges)
        }
    }
}

// Only the empty scratch field is exposed to the IME. The original draft and
// glossary stay outside it. Don't restore partial input into a new session.
@Composable
internal fun KeyboardDictationDialog(
    contract: SystemDictation,
    onDismiss: () -> Unit,
    onConfirm: (DictationResult) -> Unit,
    draft: String? = null,
) {
    val trial = draft == null
    var input by remember { mutableStateOf("") }
    var problem by remember { mutableStateOf<String?>(null) }
    val focus = remember { FocusRequester() }
    fun confirm() {
        val text = input.trim()
        when {
            trial && text.length > 80 -> problem = "请只说一个名称"
            draft != null && '\u0000' !in text && appendDraftText(draft, text) == null ->
                problem = "加入后超过 $MAX_IMPORTED_DRAFT 字，请先缩短文字"
            else -> {
                val result = contract.interpret(listOf(text))
                if (result == null) problem = "没有可用文字，请再试一次" else onConfirm(result)
            }
        }
    }
    // The focused text field must not renegotiate the platform dialog's
    // intrinsic width on every IME / cursor layout pass.
    AlertDialog(
        properties = DialogProperties(usePlatformDefaultWidth = false),
        modifier = Modifier.padding(horizontal = 16.dp).widthIn(max = 460.dp).fillMaxWidth(),
        onDismissRequest = onDismiss,
        containerColor = V2Colors.surface,
        title = { Label(if (trial) "用键盘试说" else "键盘听写", 17f, V2Colors.ink, FontWeight.SemiBold) },
        text = {
            Column(
                Modifier.fillMaxWidth().verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Label("点输入法上的麦克风说话，也可以直接输入。", 13f, V2Colors.ink(.78f))
                BasicTextField(
                    value = input,
                    onValueChange = { input = it; problem = null },
                    modifier = Modifier.fillMaxWidth().testTag("keyboard_dictation_input").focusRequester(focus),
                    textStyle = TextStyle(color = V2Colors.ink, fontSize = 16.sp, lineHeight = 23.sp),
                    cursorBrush = SolidColor(V2Colors.accent),
                    maxLines = if (trial) 2 else 5,
                    decorationBox = { field ->
                        Box(
                            Modifier.fillMaxWidth().background(V2Colors.ink(.05f), RoundedCornerShape(12.dp))
                                .heightIn(min = if (trial) 52.dp else 86.dp).padding(12.dp),
                        ) {
                            if (input.isEmpty()) Label(if (trial) "只说一个名称" else "说出想补充的内容", 15f, V2Colors.ink(.5f))
                            field()
                        }
                    },
                )
                Label(
                    problem ?: if (trial) "试说不会发到对话或自动保存。" else "仅追加到草稿，不会自动发送。",
                    12.5f, if (problem == null) V2Colors.ink(.68f) else V2Colors.rose,
                )
                LaunchedEffect(focus) { focus.requestFocus() }
            }
        },
        confirmButton = {
            TextButton(onClick = ::confirm, enabled = input.isNotBlank(), modifier = Modifier.testTag("keyboard_dictation_confirm")) {
                Label(if (trial) "查看结果" else "核对并加入", 14f, V2Colors.accent.copy(alpha = if (input.isBlank()) .45f else 1f))
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss, modifier = Modifier.testTag("keyboard_dictation_cancel")) {
                Label("取消", 14f, V2Colors.ink(.72f))
            }
        },
    )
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
    var keyboard by remember(token, inbox?.pending) { mutableStateOf(false) }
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
    fun receive(result: DictationResult) {
        if (result.review) {
            review = result
        } else {
            keyboard = false
            append(result.candidates.first())
        }
    }
    val launcher = rememberLauncherForActivityResult(contract) { result ->
        val active = waitingFor === token && current()
        waitingFor = null
        if (active && result != null) receive(result)
    }
    val launch = {
        if (waitingFor == null && current()) {
            waitingFor = token
            try {
                launcher.launch(Unit)
            } catch (_: RuntimeException) {
                waitingFor = null
                keyboard = true
            }
        }
    }
    if (keyboard && review == null && current()) {
        KeyboardDictationDialog(
            contract = contract,
            draft = draft,
            onDismiss = { keyboard = false },
            onConfirm = { result -> if (keyboard && review == null && current()) receive(result) },
        )
    }
    review?.takeIf { current() }?.let { offer ->
        val cancel = { keyboard = false; review = null }
        AlertDialog(
            onDismissRequest = cancel,
            containerColor = V2Colors.surface,
            title = { Label("点选一句加入草稿", 16f, V2Colors.ink, FontWeight.SemiBold) },
            text = {
                Column(
                    Modifier.fillMaxWidth().heightIn(max = 320.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    DictationChoices(offer, if (keyboard) "输入法原文" else "系统听写") { text ->
                        if (review === offer) {
                            cancel()
                            append(text)
                        }
                    }
                }
            },
            dismissButton = {
                TextButton(onClick = cancel) { Label("取消", 14f, V2Colors.ink(.72f)) }
            },
            confirmButton = {
                TextButton(onClick = {
                    if (review === offer) {
                        review = null
                        if (!keyboard) launch()
                    }
                }) { Label("重新说", 14f, V2Colors.accent) }
            },
        )
    }
    return launch.takeIf { current() && waitingFor == null && review == null && !keyboard }
}
