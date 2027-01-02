package top.qiuli55.flux.mobile.ui.v2

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.SystemClock
import android.speech.RecognizerIntent
import java.util.Locale
import androidx.activity.result.contract.ActivityResultContract
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.lifecycle.ViewModel
import top.qiuli55.flux.mobile.data.UploadedAttachment

// Incoming content is plain text only. Never dereference a URI, open an attachment,
// treat the text as an action or hand it to the network before a manual send.
internal const val MAX_IMPORTED_DRAFT = 8_000
internal const val SHARE_LIFETIME_MS = 5 * 60_000L

internal fun Intent.isDraftShare() =
    action == Intent.ACTION_SEND || action == Intent.ACTION_PROCESS_TEXT

internal fun Intent.sharedDraftText(): String? = runCatching {
    if (!isDraftShare() || flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0) return null
    if (!"text/plain".equals(type?.substringBefore(';')?.trim(), ignoreCase = true)) return null
    if (data != null || hasExtra(Intent.EXTRA_STREAM)) return null
    val key = if (action == Intent.ACTION_SEND) Intent.EXTRA_TEXT else Intent.EXTRA_PROCESS_TEXT
    getCharSequenceExtra(key)?.takeIf { it.length in 1..MAX_IMPORTED_DRAFT }
        ?.toString()?.takeIf { it.isNotBlank() && '\u0000' !in it }
}.getOrNull()

internal fun appendDraftText(draft: String, incoming: String): String? {
    if (incoming.isBlank() || '\u0000' in incoming || incoming.length > MAX_IMPORTED_DRAFT) return null
    val separator = if (draft.isEmpty() || draft.endsWith('\n') || incoming.startsWith('\n')) "" else "\n"
    if (draft.length > MAX_IMPORTED_DRAFT - incoming.length - separator.length) return null
    return draft + separator + incoming
}

// A fresh object even for two shares of identical text. A stale dialog cannot
// accept or cancel the next share. No SavedStateHandle, persistence, logging or bus.
internal class SharedText(val text: String, val received: Long, val fromCard: Boolean = false)
internal val LocalDraftInbox = staticCompositionLocalOf<DraftInbox?> { null }

internal class DraftInbox(private val clock: () -> Long = SystemClock::elapsedRealtime) : ViewModel() {
    var pending by mutableStateOf<SharedText?>(null)
        private set
    var shortcut by mutableStateOf<ChatShortcut?>(null)
        private set

    fun requestShortcut(next: ChatShortcut) {
        if (pending == null) shortcut = next
    }

    fun takeShortcut(): ChatShortcut? = shortcut.also { shortcut = null }

    private var owner: Pair<String, String>? = null
    // A trip to a different account, device or conversation invalidates a pending recognizer.
    var routeToken by mutableStateOf(Any())
        private set
    private var destination by mutableStateOf<String?>(null)

    fun offer(intent: Intent): Boolean {
        shortcut = null
        pending = intent.sharedDraftText()?.let { SharedText(it, clock()) }
        return pending != null
    }

    // Card labels may differ from the full prompt. Treat both as untrusted text.
    fun suggest(key: String?, text: String): Boolean {
        if (!isCurrent(key) || pending != null || appendDraftText("", text) == null) return false
        pending = SharedText(text, clock(), fromCard = true)
        return true
    }

    /** A cold launch may wait for authentication restoration, never for a different login. */
    fun route(account: String, node: String, draftKey: String?) {
        val next = account to node
        if (owner != next || destination != draftKey) routeToken = Any()
        if ((owner != null && owner != next) || (destination != null && destination != draftKey)) {
            pending = null
            shortcut = null
        }
        owner = next
        destination = draftKey
    }

    fun clearSession() {
        if (owner != null || destination != null) routeToken = Any()
        shortcut = null
        pending = null
        owner = null
        destination = null
    }

    fun isCurrent(key: String?) = key != null && key == destination
    fun forDraft(key: String?): SharedText? = if (isCurrent(key)) pending else null

    fun discard(offer: SharedText) {
        if (offer === pending) pending = null
    }

    fun remaining(offer: SharedText): Long = (SHARE_LIFETIME_MS - (clock() - offer.received)).coerceAtLeast(0)

    fun consume(offer: SharedText, key: String?, draft: String): String? {
        if (offer !== forDraft(key) || remaining(offer) == 0L) return null
        val merged = appendDraftText(draft, offer.text) ?: return null
        discard(offer)
        return merged
    }
}

/** One upload slot per visible new draft. A late result cannot add to, or unlock, another draft. */
internal class DraftUploads {
    private var left = false
    private var ticket by mutableStateOf<Any?>(null)
    val busy get() = ticket != null

    fun leave() {
        left = true
        ticket = null
    }

    fun begin(
        current: () -> Boolean,
        receive: (UploadedAttachment) -> Unit,
        report: (String) -> Unit,
    ): DraftUpload? {
        if (left || busy || !current()) return null
        val id = Any()
        ticket = id
        fun active() = ticket === id && current()
        return DraftUpload(
            active = ::active,
            accept = { if (active()) receive(it) },
            error = { if (active()) report(it) },
            finish = { if (ticket === id) ticket = null },
        )
    }
}

internal class DraftUpload(
    val active: () -> Boolean,
    val accept: (UploadedAttachment) -> Unit,
    val error: (String) -> Unit,
    val finish: () -> Unit,
)

internal data class DictationResult(
    val candidates: List<String>,
    val review: Boolean,
    val suggestion: TermSuggestion? = null,
)

// Some recognizers return a bracketed sound label as their first transcript.
// Filter only an entire explicit label. "查一下咳嗽" and "[笑声] 然后继续" are real drafts.
private val nonSpeechLabels = setOf(
    "咳嗽", "咳嗽声", "咳咳", "清嗓", "清嗓子", "清嗓声", "噪音", "噪声", "音乐", "静音",
    "笑声", "大笑", "打喷嚏", "喷嚏", "喷嚏声", "提示音",
    "cough", "coughing", "throat clearing", "clears throat", "noise", "silence", "music",
    "laughter", "laughing", "laughs", "sneeze", "sneezing", "beep",
)

private fun String.isSoundLabel(): Boolean {
    if (length !in 3..48) return false
    val close = when (first()) {
        '[' -> ']'
        '【' -> '】'
        '（' -> '）'
        '(' -> ')'
        else -> return false
    }
    return last() == close && substring(1, lastIndex).trim().lowercase() in nonSpeechLabels
}

// A bare written "咳咳" could be a cough or intentional text. Ask once and
// let the user keep it verbatim. Never infer this from a longer sentence.
private fun String.isBareCough(): Boolean {
    if (length !in 2..48) return false
    return count { it == '咳' } >= 2 && all { it == '咳' || it.isWhitespace() || it in "、，,。.！!?？…~～" }
}

// A small edit can invert consent or change a numeric target, even with a large score gap.
// Keep the user's exact words for display and insertion, never parse any text as a command.
private val decisionWord = Regex(
    "不|别|勿|禁止|只读|只用|只看|仅用|仅查看|停|开启|打开|关闭|运行|重启|恢复|继续|中止|撤回|确认|批准|同意|允许|" +
        "拒绝|取消|删除|清空|发送|发给|执行|发布|部署|付款|转账|重试|重复|再做|\\d|" +
        """\b(?:stop|start|cancel|pause|resume|approve|reject|send|open|close|not|no|never|delete|allow|deny|don['’]?t)\b""",
    RegexOption.IGNORE_CASE,
)
private val countWithUnit = Regex("[零〇一二两三四五六七八九十百千万亿][号个元次台份条分秒点]")

// A high-scoring transcript can still drop an entire time range. Compare just the
// time expressions, so ordinary filler elsewhere doesn't force a second tap.
private const val CLOCK_NUMBER = "[零〇一二两三四五六七八九十]{1,4}"
private val scheduleTerm = Regex(
    "大前天|大后天|[前昨今明后]天|[昨今明][日早晚]|凌晨|早上|上午|中午|下午|傍晚|晚上|深夜|" +
        "(?:上上|下下|[上下这本])?(?:周|星期|礼拜)[一二三四五六日天末]|(?:上上|下下|[上下这本])(?:周|星期|礼拜|个月|月)|" +
        "${CLOCK_NUMBER}点(?:半|一刻|三刻|${CLOCK_NUMBER}分?)?|${CLOCK_NUMBER}[月日号]",
)
private fun String.scheduleTerms() = scheduleTerm.findAll(this).map { it.value }.toList()

// Preserve the order of counts and durations. Ordinary filler such as “一个”
// alone should not introduce a choice.
private val measurement = Regex("[零〇一二两三四五六七八九十百千万亿]{1,12}(?:个月|个?小时|分钟|秒钟?|元|次|台|份)")
private fun String.measurements() = measurement.findAll(this).map { it.value }.toList()

// Some vendors provide no confidence scores even for two identical sentences
// with and without a Chinese full stop. Exempt only that narrow variation and
// the final question mark on an explicit question. Keep code and actions out.
private fun String.plainSentence(): String {
    val end = when {
        endsWith("。") || endsWith("吗？") || endsWith("呢？") -> lastIndex
        else -> length
    }
    return substring(0, end)
}

private fun incidentalPunctuation(first: String, other: String): Boolean {
    val plain = first.plainSentence()
    return plain.isNotEmpty() && plain == other.plainSentence() &&
        plain.all { it in '\u4e00'..'\u9fff' } && !decisionWord.containsMatchIn(plain) &&
        !measurement.containsMatchIn(plain)
}

// Only ignore a conversational lead-in in front of the same restrictive request.
// Never rewrite or lowercase actual targets, constraints or the text put in the draft.
private val politeLead = Regex("""^(?:行[，,]\s*|请)(?=只用|只读|只看|仅用|仅查看)""")
private fun String.comparisonText() = trimEnd('。', '！', '!').replaceFirst(politeLead, "")

// A product does not have to be in our glossary to matter. If the recognizer
// changed, dropped or reordered a Latin name in Chinese speech, keep both
// candidates for review. Do not guess a spelling for an unknown name.
private val latinPart = Regex("""[a-zA-Zａ-ｚＡ-Ｚ][a-zA-Zａ-ｚＡ-Ｚ0-9０-９_#+./-]*""")
private fun String.latinParts() = latinPart.findAll(this).map { it.value.trimEnd('.') }.toList()

// In English, comparing every word would interrupt ordinary speech. Look for
// initials, identifiers and names capitalized beyond the start of a sentence.
private fun List<String>.nameHints(): List<String> = filterIndexed { index, word ->
    if (word.length == 1) {
        // Spelled-out initials such as "R P C", but not the pronoun "I".
        word[0].isUpperCase() && (getOrNull(index - 1)?.singleOrNull()?.isUpperCase() == true ||
            getOrNull(index + 1)?.singleOrNull()?.isUpperCase() == true)
    } else {
        (index > 0 && word.first().isUpperCase()) || word.drop(1).any { !it.isLowerCase() }
    }
}

private fun differentNames(first: String, other: String): Boolean {
    val mixed = first.any { it in '\u4e00'..'\u9fff' } || other.any { it in '\u4e00'..'\u9fff' }
    val left = first.latinParts()
    val right = other.latinParts()
    if (left == right) return false
    if (mixed || (latinPart.matches(first) && latinPart.matches(other))) return true
    // Use the same hints for both options. A name may move to the front when
    // the recognizer drops a lead-in. Keep order and repeated names significant.
    val names = (left.nameHints() + right.nameHints()).toHashSet()
    return names.isNotEmpty() && left.filter { it in names } != right.filter { it in names }
}

private fun needsChoice(first: String, other: String): Boolean {
    if (first == other) return false
    if (decisionWord.containsMatchIn(first) || decisionWord.containsMatchIn(other)) return true
    if (differentNames(first, other)) return true
    if (first.scheduleTerms() != other.scheduleTerms() || first.measurements() != other.measurements()) return true
    // Two counts warrant a check. A conversational filler like “一个”
    // in an otherwise ordinary, high-confidence transcript should not force a dialog.
    return countWithUnit.containsMatchIn(first) && countWithUnit.containsMatchIn(other)
}

// Scores are optional vendor hints. Compare the original indexes before dropping blanks/duplicates.
// These rules only affect the draft UI. We cannot classify recorded sound or authorize actions here.
internal fun dictationResult(
    results: List<String?>,
    scores: FloatArray?,
    lexicon: DictationLexicon = DictationLexicon.standard,
): DictationResult? {
    val options = results.take(8).mapIndexedNotNull { index, raw ->
        val text = raw?.trim()?.takeIf { it.isNotEmpty() } ?: return@mapIndexedNotNull null
        if (text.length > MAX_IMPORTED_DRAFT || '\u0000' in text) return null
        if (text.none(Char::isLetterOrDigit) || text.isSoundLabel()) {
            // Do not promote a noisy recognizer's speculative alternatives above its first result.
            if (results.take(index).all { it.isNullOrBlank() }) return null
            return@mapIndexedNotNull null
        }
        text to scores?.getOrNull(index)?.takeIf { it in 0f..1f }
    }.distinctBy { it.first }.take(3)
    val first = options.firstOrNull()?.second
    if (options.isEmpty()) return null
    val primary = options.first().first
    if (primary.isBareCough()) return DictationResult(listOf(primary), review = true)
    val firstText = primary.comparisonText()
    val scan = lexicon.scan(primary)
    val review = scan.suggestion != null || (first != null && first < .55f) ||
        options.drop(1).any { (choice, score) ->
            if (scan.targets.isEmpty() && incidentalPunctuation(primary, choice)) return@any false
            first == null || score == null || first - score < .15f ||
                needsChoice(firstText, choice.comparisonText()) || scan.targets != lexicon.scan(choice).targets
        }
    return DictationResult(options.map { it.first }, review, scan.suggestion)
}

internal fun dictationLanguages(locale: Locale): ArrayList<String> {
    val region = locale.country.takeIf { it.length == 2 }
    val chinese = if (locale.language == "zh") region ?: "CN" else "CN"
    val english = if (locale.language == "en") region ?: "US" else "US"
    return arrayListOf("zh-$chinese", "en-$english")
}

/** The recognizer app owns capture. Flux never requests RECORD_AUDIO or stores audio. */
internal class SystemDictation(
    private val lexicon: DictationLexicon = DictationLexicon.standard,
    private val switchLanguages: Boolean = false,
    private val termTrial: Boolean = false,
) : ActivityResultContract<Unit, DictationResult?>() {
    override fun createIntent(context: Context, input: Unit): Intent =
        Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true)
            .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            .putExtra(RecognizerIntent.EXTRA_PROMPT, if (termTrial) "只说一个名称，试说不会发到对话" else "说完后可在 Flux 草稿中修改")
            .apply {
                if (Build.VERSION.SDK_INT >= 33) {
                    putStringArrayListExtra(RecognizerIntent.EXTRA_BIASING_STRINGS, ArrayList(speechVocabulary))
                }
                // Some recognition services fail a switch without both language packs.
                // Keep the user's original recognizer settings until explicitly enabled.
                if (switchLanguages && Build.VERSION.SDK_INT >= 34) {
                    val languages = dictationLanguages(context.resources.configuration.locales[0])
                    putExtra(RecognizerIntent.EXTRA_LANGUAGE, languages.first())
                    putExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_SWITCH, RecognizerIntent.LANGUAGE_SWITCH_HIGH_PRECISION)
                    putStringArrayListExtra(RecognizerIntent.EXTRA_LANGUAGE_SWITCH_ALLOWED_LANGUAGES, languages)
                }
            }

    // Some devices expose a voice keyboard but no speech activity. Apply the
    // same local glossary and noise rules to text from either source.
    fun interpret(candidates: List<String?>, scores: FloatArray? = null): DictationResult? {
        val result = dictationResult(candidates, scores, lexicon) ?: return null
        return result.takeUnless { termTrial && it.candidates.first().isBareCough() }
    }

    override fun parseResult(resultCode: Int, intent: Intent?): DictationResult? {
        if (resultCode != Activity.RESULT_OK || intent == null) return null
        return runCatching {
            interpret(
                intent.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS).orEmpty(),
                intent.getFloatArrayExtra(RecognizerIntent.EXTRA_CONFIDENCE_SCORES),
            )
        }.getOrNull()
    }
}
