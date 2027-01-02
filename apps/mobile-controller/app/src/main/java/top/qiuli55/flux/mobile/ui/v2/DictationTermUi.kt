package top.qiuli55.flux.mobile.ui.v2

import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp

@Composable
internal fun DictationTermSettings(profile: DictationProfile) {
    var open by remember(profile) { mutableStateOf(false) }
    val count = profile.options.terms.size
    SettingsActionRow(
        icon = Icons.Outlined.Mic,
        title = "听写术语",
        description = if (count > 0) "中英混说 · $count 个自定义词条" else "英文产品名、技术缩写与常用说法",
        danger = false,
        onClick = { open = true },
    )
    if (open) key(profile) {
        DictationTermEditor(profile) { open = false }
    }
}

@Composable
private fun DictationTermEditor(profile: DictationProfile, dismiss: () -> Unit) {
    // No edit is persisted until Save. Back and Cancel also undo pending removals.
    val initial = profile.options
    var terms by remember { mutableStateOf(initial.terms) }
    var bilingual by remember { mutableStateOf(initial.switchLanguages) }
    var spelling by remember { mutableStateOf("") }
    var heard by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    val scroll = rememberScrollState()
    // Trial results live only in this editor. Never route them to a draft or
    // include the user's spellings in a speech request.
    var listening by remember { mutableStateOf(false) }
    var keyboard by remember { mutableStateOf(false) }
    var sample by remember { mutableStateOf<String?>(null) }
    var fromKeyboard by remember { mutableStateOf(false) }
    var notice by remember { mutableStateOf<String?>(null) }
    val contract = remember(bilingual) { SystemDictation(switchLanguages = bilingual, termTrial = true) }
    fun showTrial(result: DictationResult?, keyboardInput: Boolean = false) {
        fromKeyboard = keyboardInput
        val raw = result?.candidates?.firstOrNull()
        when {
            raw.isNullOrBlank() -> notice = "没有收到可用文字，可以重试或手动填写"
            raw.length > 80 -> notice = "请只说一个名称"
            raw.looksLikePrivateTerm() -> notice = "这段文字可能含有密钥或个人信息，已忽略"
            else -> sample = raw
        }
    }
    val trial = rememberLauncherForActivityResult(contract) { result ->
        if (listening) {
            listening = false
            showTrial(result)
        }
    }
    LaunchedEffect(sample, notice) {
        if (sample != null || notice != null) scroll.scrollTo(0)
    }
    fun tryWord() {
        if (listening) return
        notice = null
        sample = null
        listening = true
        try {
            trial.launch(Unit)
        } catch (_: RuntimeException) {
            listening = false
            keyboard = true
        }
    }
    fun save() {
        val addition = DictationTerm(spelling.trim(), heard.trim()).takeIf {
            it.spelling.isNotEmpty() || it.heard.isNotEmpty()
        }
        error = addition?.errorWith(terms)
        if (error != null) return
        val next = DictationOptions(if (addition == null) terms else terms + addition, bilingual)
        if (profile.save(next)) dismiss() else error = "未能保存，请重试"
    }

    // Give both text fields one stable width, including during IME and
    // error-message relayout. Keep the editor compact on large displays.
    AlertDialog(
        properties = DialogProperties(usePlatformDefaultWidth = false),
        modifier = Modifier.padding(horizontal = 16.dp).widthIn(max = 460.dp).fillMaxWidth(),
        onDismissRequest = dismiss,
        containerColor = V2Colors.surface,
        title = {
            // The dialog has its own focus owner, separate from the settings page.
            val dialogFocus = LocalFocusManager.current
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.weight(1f)) { Label("听写术语", 18f, V2Colors.ink, FontWeight.SemiBold) }
                TextButton(
                    onClick = {
                        dialogFocus.clearFocus()
                        tryWord()
                    },
                    enabled = !listening,
                    modifier = Modifier.testTag("term_trial"),
                ) {
                    Label(if (sample == null) "试说" else "重说", 14f, V2Colors.accent)
                }
            }
        },
        text = {
            Column(
                Modifier.fillMaxWidth().heightIn(max = 436.dp).verticalScroll(scroll),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                val raw = sample
                if (raw == null) {
                    Label(notice ?: "已内置 Codex、GitHub、MCP 等。试说一个名称，结果不会发到对话。", 13f, V2Colors.ink(.78f))
                } else {
                    TrialFeedback(raw, spelling.trim(), heard.trim(), terms, fromKeyboard) {
                        heard = it
                        sample = null
                        error = null
                    }
                }
                V2Field(
                    "英文名称", spelling, "例如 Supabase",
                    { spelling = it; error = null }, Modifier.testTag("term_spelling"), keyboardType = KeyboardType.Ascii,
                )
                V2Field(
                    "常被听成（可选）", heard, "例如 苏帕贝斯",
                    { heard = it; error = null }, Modifier.testTag("term_heard"),
                )
                error?.let { Label(it, 12.5f, V2Colors.rose) }
                Label(
                    if (profile.persistent) "自定义词条只保存在这台手机的当前账号下，不传给识别服务。"
                    else "自定义词条仅在本次连接中生效，不传给识别服务。",
                    12f, V2Colors.ink(.65f),
                )
                if (Build.VERSION.SDK_INT >= 34) {
                    ThinDivider(V2Colors.ink(.08f))
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f).padding(end = 12.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                            Label("中英自动切换", 14f, weight = FontWeight.Medium)
                            Label("适合整句切换。需要系统识别器支持并已装好中英文语音包。", 12f, V2Colors.ink(.65f))
                        }
                        LightSwitch(bilingual, { bilingual = it }, Modifier.testTag("dictation_bilingual"))
                    }
                }
                if (terms.isNotEmpty()) {
                    ThinDivider(V2Colors.ink(.08f))
                    Label("我的词条 · " + terms.size, 12f, V2Colors.ink(.65f))
                }
                for (term in terms) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Label(term.spelling, 14f, weight = FontWeight.Medium)
                            if (term.heard.isNotBlank()) Label(term.heard, 12f, V2Colors.ink(.68f))
                        }
                        TextButton(onClick = { terms = terms - term; error = null }) {
                            Label("移除", 13f, V2Colors.rose)
                        }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = ::save, enabled = !listening) { Label("保存", 14f, V2Colors.accent) } },
        dismissButton = { TextButton(onClick = dismiss) { Label("取消", 14f, V2Colors.ink(.75f)) } },
    )
    if (keyboard) {
        KeyboardDictationDialog(
            contract = contract,
            onDismiss = { keyboard = false },
            onConfirm = { result ->
                if (keyboard) {
                    keyboard = false
                    showTrial(result, keyboardInput = true)
                }
            },
        )
    }
}

@Composable
private fun TrialFeedback(
    raw: String,
    spelling: String,
    heard: String,
    terms: List<DictationTerm>,
    fromKeyboard: Boolean,
    fill: (String) -> Unit,
) {
    val word = raw.trimEnd('。', '，', ',', '.', '！', '!', '?', '？').trim()
    val suggested = remember(terms, word) {
        val lexicon = if (terms.isEmpty()) DictationLexicon.standard else DictationLexicon(terms)
        lexicon.scan(word).suggestion?.text
    }
    val problem = DictationTerm(spelling, word).errorWith(terms)
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Label(if (fromKeyboard) "输入法原文「$raw」" else "系统听到「$raw」", 14f, weight = FontWeight.Medium)
        if (suggested != null) Label("听写会建议「$suggested」", 13f, V2Colors.accent)
        when {
            spelling.isEmpty() -> Label("填写英文名称后，可以选用听错的词。", 12f, V2Colors.ink(.68f))
            spelling == word -> Label("与英文名称一致。", 12f, V2Colors.ink(.68f))
            word == heard -> Label("与下方误听写法一致。", 12f, V2Colors.ink(.68f))
            problem == null -> TextButton(onClick = { fill(word) }, modifier = Modifier.testTag("term_use_trial")) {
                Label(if (heard.isBlank()) "填入误听词" else "替换误听词", 14f, V2Colors.accent)
            }
            suggested != spelling -> Label(problem, 12f, V2Colors.ink(.68f))
        }
    }
}
