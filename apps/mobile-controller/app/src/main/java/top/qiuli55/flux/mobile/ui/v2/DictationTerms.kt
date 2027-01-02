package top.qiuli55.flux.mobile.ui.v2

// Only public names go in Android's recognition request. Fixups and personal words
// below are applied to returned text on this device and always require a choice.
private val products = listOf(
    "Flux", "Flux Bot", "Codex", "Claude Code", "Claude", "OpenCode", "Cursor", "Kiro", "Gemini",
    "Kimi", "DeepSeek", "Qwen", "GitHub", "GitHub Actions", "GitLab", "OpenAI", "ChatGPT", "Anthropic",
    "New API", "VS Code", "Android", "Windows", "Linux", "Google Drive", "Tailscale", "rclone",
    "Docker", "Kubernetes", "Gradle", "Kotlin", "Python", "TypeScript", "JavaScript", "Node.js",
    "FastAPI", "PostgreSQL", "SQLite", "Redis", "WebView", "PowerShell", "OAuth", "WebSocket",
    "Trae", "Antigravity", "Figma", "JetBrains", "Cloudflare", "Chrome", "Vercel", "C++", "C#",
    "Grok", "PalmShell", "GitHub Copilot", "Copilot",
)
private val acronyms = listOf(
    "MCP", "SDK", "API", "CLI", "IDE", "APK", "ADB", "SSH", "SSE", "TTS", "ASR", "RAG",
    "LLM", "GPU", "CPU", "HTTP", "HTTPS", "JSON", "SQL", "JWT", "URL", "DNS", "VPN", "PR", "CI", "CD", "AI", "GPT", "OCR",
)
// Recognize common spoken file formats locally. These do not expand the fixed list
// passed to the speech provider or displace the product names from that list.
private val localFormats = listOf(
    "PDF", "PNG", "JPG", "JPEG", "GIF", "SVG", "MP3", "MP4", "CSV", "ZIP",
    "PPT", "PPTX", "DOCX", "XLSX", "HTML", "CSS", "XML", "YAML", "USB", "WiFi",
)
private val chineseTerms = listOf(
    "工作区", "上下文", "密钥库", "内置模型", "对话任务", "软插队",
    "终端", "日志", "项目", "仓库", "分支", "文件", "文档", "服务器", "数据库", "日历",
)
internal val speechVocabulary = products + acronyms + chineseTerms

internal data class DictationTerm(val spelling: String, val heard: String = "")
internal data class DictationOptions(
    val terms: List<DictationTerm> = emptyList(),
    val switchLanguages: Boolean = false,
)
internal const val MAX_PERSONAL_TERMS = 24

// Use explicit variants only. "Cloud Code", "code", "go", etc. are valid
// terms in their own right. Never use edit distance to guess a product name.
private val privateSpellings = mapOf(
    "扣代克斯" to "Codex", "扣戴克斯" to "Codex", "克劳德" to "Claude",
    "克劳德code" to "Claude Code", "吉特哈布" to "GitHub", "nodejs" to "Node.js",
    "cplusplus" to "C++", "csharp" to "C#", "弗拉克斯" to "Flux", "弗勒克斯" to "Flux",
    "艾姆西皮" to "MCP", "艾姆西批" to "MCP", "艾斯迪凯" to "SDK", "艾斯迪开" to "SDK",
    "诶皮艾" to "API", "诶批艾" to "API", "吉皮提" to "GPT", "吉批提" to "GPT",
)

private fun Char.foldLetter(): Char =
    (if (this in '！'..'～') (code - 0xfee0).toChar() else this).lowercaseChar()
private fun Char.isGap() = this == ' ' || this == '\u3000'
private fun String.lookupKey() = buildString {
    for (char in this@lookupKey) if (!char.isGap()) append(char.foldLetter())
}

private val splitProducts = setOf("GitHub", "GitHub Actions", "GitHub Copilot", "GitLab", "Docker Desktop", "Docker Hub")
private val publicForms = buildMap {
    for (name in speechVocabulary) put(name.lookupKey(), name)
    for (name in splitProducts) put(name.lookupKey(), name)
    for (name in localFormats) put(name.lookupKey(), name)
    put("mp三", "MP3")
    put("mp四", "MP4")
    for (name in acronyms + localFormats) put(name.toList().joinToString(".").lookupKey(), name)
    putAll(privateSpellings)
}
private val validSpelling = Regex("[A-Za-z][A-Za-z0-9 +.#-]{1,39}")
private val alternate = Regex("[A-Za-z0-9一-龥 +.#-]{2,40}")
private val sensitive = Regex("""(?i)(?:^(?:sk-|ghp|github-pat|xox[baprs]-|eyJ)|[0-9]{7}|[a-z0-9]{25})""")
// A personal correction must not turn a decision word into a product name.
private val controlAlias = Regex(
    "停|不|别|勿|只读|取消|撤回|允许|同意|拒绝|确认|批准|发给|发送|执行|删除|清空|付款|转账|部署|发布|重试|" +
        """\b(?:stop|cancel|allow|accept|deny|yes|no|not|never|send|delete|run|resume|approve|reject)\b""",
    RegexOption.IGNORE_CASE,
)

internal fun String.looksLikePrivateTerm() = sensitive.containsMatchIn(this)

internal fun DictationTerm.errorWith(others: List<DictationTerm>): String? {
    val key = spelling.lookupKey()
    val alias = heard.lookupKey()
    val label = this.spelling
    return when {
        !label.matches(validSpelling) || label != label.trim() ||
            label.contains("  ") || (label.count(Char::isLetterOrDigit) < 2 && key !in publicForms) ->
            "英文名称限 2 至 40 个字符，可包含数字、空格、点、短横线、+ 和 #"
        heard.isNotEmpty() && (!alternate.matches(heard) || heard != heard.trim() ||
            heard.count(Char::isLetterOrDigit) < 2 || controlAlias.containsMatchIn(heard)) ->
            "请只填写听错的词，至少两个字或字母，不含指令"
        label.looksLikePrivateTerm() || heard.looksLikePrivateTerm() -> "请勿填写密钥或个人信息"
        others.size >= MAX_PERSONAL_TERMS -> "最多保存 24 条，先移除不用的词"
        publicForms[key]?.let { it != label } == true -> "已有标准写法 " + publicForms[key]
        alias in publicForms && publicForms[alias] != label -> "这个读法已对应 " + publicForms[alias]
        key == alias || (alias.isEmpty() && key in publicForms) || publicForms[alias] == label -> "已能识别这个写法"
        others.any { it.spelling.lookupKey() == key && it.spelling != label } -> "已有同名术语，请统一大小写"
        others.any { it.spelling.lookupKey() == alias || it.heard.lookupKey() == key ||
            (alias.isNotEmpty() && it.heard.lookupKey() == alias) || (alias.isEmpty() && it.spelling == label) } ->
            "这个写法已经添加过了"
        else -> null
    }
}

internal data class TermChange(val heard: IntRange, val spelling: IntRange)
internal data class TermSuggestion(val text: String, val changes: List<TermChange>)
internal data class TermScan(val targets: List<String>, val suggestion: TermSuggestion?)

// A prefix tree bounds each lookup by the longest term. A single scan can match
// "让 ClaudeCode 用 m c p 查 Git Hub" without crossing punctuation, matching
// pieces of identifiers, or recursively correcting a previously suggested word.
internal class DictationLexicon(terms: List<DictationTerm> = emptyList()) {
    private class Node {
        val edges = mutableMapOf<Char, Node>()
        var word: String? = null
    }
    private val root = Node()

    init {
        fun add(form: String, name: String) {
            var node = root
            for (letter in form) node = node.edges.getOrPut(letter) { Node() }
            node.word = name
        }
        for ((form, name) in publicForms) add(form, name)
        terms.forEachIndexed { index, term ->
            require(term.errorWith(terms.take(index)) == null)
            add(term.spelling.lookupKey(), term.spelling)
            if (term.heard.isNotEmpty()) add(term.heard.lookupKey(), term.spelling)
        }
    }

    private fun Char.isIdentifier() = foldLetter().let { it in 'a'..'z' || it in '0'..'9' || it in "_-+#" }
    private fun Char.isLink() = isIdentifier() || this in "/\\@=$~%"
    private fun String.continuesAt(i: Int): Boolean {
        val c = getOrNull(i) ?: return false
        return c.isLink() || (c in ".:" && getOrNull(i + 1)?.isLink() == true)
    }

    private fun looksLikeCommand(rawLine: String): Boolean {
        val line = rawLine.trimStart()
        if (!literalCommand.containsMatchIn(line)) return false
        // A recognizer may split GitHub at the start of a sentence. Only make
        // an exception for a complete spoken name, never for arbitrary arguments.
        val prefix = line.takeWhile { it !in '一'..'龥' && it !in "，。！？、" }
        val key = prefix.lookupKey()
        if (publicForms[key] in splitProducts) return false
        // "ssh key" alone could be a literal invocation. Require Chinese context.
        return prefix.length == line.length || key !in spokenPhrases
    }

    fun scan(text: String): TermScan {
        // Shell lines often rely on exact casing. Do not even offer to reformat them.
        if (text.lineSequence().any(::looksLikeCommand)) return TermScan(emptyList(), null)
        val targets = mutableListOf<String>()
        val changes = mutableListOf<TermChange>()
        var result: StringBuilder? = null
        var copied = 0
        var code = false
        var i = 0
        while (i < text.length) {
            val start = i++
            val first = text[start]
            if (first == '\u0060') code = !code
            if (code || first.isGap()) continue
            val previous = text.getOrNull(start - 1)
            if (previous != null && (previous.isLink() || previous == '.')) continue
            // Keep namespace:identifier and URI query parameters verbatim. A
            // Chinese lead-in such as “检查:api” still permits a suggestion.
            if (previous != null && previous in ":?&" && text.getOrNull(start - 2)?.isLink() == true) continue
            var node = root.edges[first.foldLetter()] ?: continue
            var word: String? = null
            var j = i
            while (true) {
                if (node.word != null && !text.continuesAt(j)) {
                    word = node.word
                    i = j
                }
                while (j < text.length && text[j].isGap()) j++
                if (j >= text.length) break
                node = node.edges[text[j++].foldLetter()] ?: break
            }
            if (word == null) continue
            targets += word
            if (text.regionMatches(start, word, 0, word.length) && i - start == word.length) continue
            val buffer = result ?: StringBuilder().also { result = it }
            buffer.append(text, copied, start)
            changes += TermChange(start until i, buffer.length until buffer.length + word.length)
            buffer.append(word)
            copied = i
        }
        val suggestion = result?.append(text, copied, text.length)
            ?.takeIf { it.length <= MAX_IMPORTED_DRAFT }?.let { TermSuggestion(it.toString(), changes) }
        return TermScan(targets, suggestion)
    }

    companion object {
        private val spokenPhrases = setOf("sshkey", "pythonsdk", "pythonapi")
        private val literalCommand = Regex(
            """(?i)^(?:(?:cd|git|npm|npx|pnpm|yarn|pip3?|curl|sudo|adb|ssh|docker|python3?|apt|brew)\s+[a-z0-9./-]|[a-z][\w.-]*\s+--|\$ |#!)""",
        )
        val standard by lazy { DictationLexicon() }
    }
}
