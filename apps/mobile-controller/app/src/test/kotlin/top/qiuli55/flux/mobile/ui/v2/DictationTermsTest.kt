package top.qiuli55.flux.mobile.ui.v2

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.speech.RecognizerIntent
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.AccountSession

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class DictationTermsTest {
    private val context: Context get() = RuntimeEnvironment.getApplication()
    private val standard = DictationLexicon.standard
    private val scores = floatArrayOf(.98f, .09f)

    @Test fun oneTranscriptCanSuggestSeveralNamesAndKeepsTheOriginalAndExactRanges() {
        val input = "🙂让 claude code 用 M C P 查 git hub 上的 A P I"
        val result = dictationResult(listOf(input), scores)!!
        val suggestion = requireNotNull(result.suggestion)
        assertTrue(result.review)
        assertEquals(listOf(input), result.candidates)
        assertEquals("🙂让 Claude Code 用 MCP 查 GitHub 上的 API", suggestion.text)
        assertEquals(listOf("claude code", "M C P", "git hub", "A P I"), suggestion.changes.map { input.substring(it.heard) })
        assertEquals(listOf("Claude Code", "MCP", "GitHub", "API"), suggestion.changes.map { suggestion.text.substring(it.spelling) })
        assertNull(standard.scan(suggestion.text).suggestion)
    }

    @Test fun splitTermsFullWidthLettersAndSpelledOutInitialsKeepChineseAndPunctuation() {
        val pairs = mapOf(
            "把图片给code x和Ｃｕｒｓｏｒ看" to "把图片给Codex和Cursor看",
            "帮我用克劳德 code" to "帮我用Claude Code",
            "把 s d k 加入 android" to "把 SDK 加入 Android",
            "对照git hub actions与Git Lab" to "对照GitHub Actions与GitLab",
            "请核对Ｍ．Ｃ．Ｐ 和 A.P.I 的输出" to "请核对MCP 和 API 的输出",
            "查下 fast api，接上 new api。" to "查下 FastAPI，接上 New API。",
            "使用 open code、vs code 和 node js" to "使用 OpenCode、VS Code 和 Node.js",
            "先看open ai的chat g p t，再看deep seek" to "先看OpenAI的ChatGPT，再看DeepSeek",
            "在flux bot里试kiro和qwen" to "在Flux Bot里试Kiro和Qwen",
            "不要执行sdk，只看git hub" to "不要执行SDK，只看GitHub",
            "请从弗拉克斯里查艾姆西皮的诶皮艾" to "请从Flux里查MCP的API",
            "查 git hub copilot 和 g p t 的区别" to "查 GitHub Copilot 和 GPT 的区别",
            "打开 palm shell 看 o c r 的结果" to "打开 PalmShell 看 OCR 的结果",
        )
        for ((source, expected) in pairs) {
            val offer = dictationResult(listOf(source), null)!!
            assertTrue(source, offer.review)
            assertEquals(source, expected, offer.suggestion?.text)
            assertEquals(source, offer.candidates.single())
        }
    }

    @Test fun splitNamesAtTheBeginningOfADictatedQuestionAreStillSuggested() {
        for ((raw, expected) in listOf(
            "git hub 上有新提交吗" to "GitHub 上有新提交吗",
            "git hub上面看看" to "GitHub上面看看",
            "git h u b actions 今天没有跑" to "GitHub Actions 今天没有跑",
            "Git Hub Copilot、git lab哪个更好" to "GitHub Copilot、GitLab哪个更好",
            "git lab" to "GitLab", "git hub" to "GitHub",
            "docker desktop 怎么安装" to "Docker Desktop 怎么安装",
            "Docker hub 有更新吗" to "Docker Hub 有更新吗",
            "ssh key 帮我看下" to "SSH key 帮我看下",
            "python SDK 能调用吗" to "Python SDK 能调用吗",
            "用 code x 查下\ngit hub actions" to "用 Codex 查下\nGitHub Actions",
        )) {
            val result = dictationResult(listOf(raw), scores)!!
            assertEquals(raw, expected, result.suggestion?.text)
            assertTrue(raw, result.review)
            assertEquals(listOf(raw), result.candidates)
            assertNull(standard.scan(expected).suggestion)
        }
        assertFalse("Docker Desktop" in speechVocabulary)
        assertFalse("Docker Hub" in speechVocabulary)
    }

    @Test fun toolNamesDoNotOverrideCommandsArgumentsOrPersonalAliasGuards() {
        val local = DictationLexicon(listOf(DictationTerm("MyRepository", "git status")))
        for (line in listOf(
            "git status", "git pull origin main", "git hub --help", "git hub/actions", "git hub.dev",
            "git lab push", "git hub actions list", "docker desktop start", "docker hub --help",
            "ssh key", "ssh key uptime", "python api.py", "python sdk --help", "python -m http.server",
            "git hub上有提交吗\n  git status", "git lab\r\n\tgit clone https://example.test",
            "git hub actions\n$ docker desktop start", "git status 执行失败", "git hub --help 看一下",
        )) assertEquals(line, TermScan(emptyList(), null), local.scan(line))
    }

    @Test fun correctlyWrittenWordsDoNotOpenAChoiceAndRealProductDifferencesDo() {
        for (name in speechVocabulary) {
            val phrase = "看一下" + name + "的配置"
            val result = dictationResult(listOf(phrase), null)!!
            assertFalse(name, result.review)
            assertNull(name, result.suggestion)
        }
        for ((a,b) in listOf(
            "给 Claude" to "给 Claude Code",
            "叫 Cursor" to "叫 Kiro",
            "查 MCP 状态" to "查 API 状态",
            "查 GitHub Actions" to "查 GitHub",
            "先看 Codex 再看 Claude" to "先看 Claude 再看 Codex",
            "用 Cloud Code" to "用 Claude Code",
            "比较 OpenAI 和 OpenAI" to "比较 OpenAI",
        )) {
            assertTrue(a, dictationResult(listOf(a,b), scores)!!.review)
            assertTrue(b, dictationResult(listOf(b,a), scores)!!.review)
        }
    }

    @Test fun namesOutsideTheGlossaryAndLostIdentifiersStillGetCompared() {
        for ((a, b) in listOf(
            "看下Supabase" to "看下Superbase", "试一下Linear" to "试一下另一个",
            "对照Dify和Coze" to "对照Coze和Dify", "查看Redis和Pinecone" to "查看Redis和Pine",
            "查下 GraphQL" to "查下 Graph Q", "查一下PDF" to "查一下PPT",
            "比较foo_id" to "比较foo-ID", "查一下Ｆｌｏｗ" to "查一下Ｆｌｏ",
            "看看项目Vite" to "看看项目Vitest", "Supabase" to "Superbase",
        )) {
            for (pair in listOf(listOf(a, b), listOf(b, a))) {
                assertEquals(a, DictationResult(pair, true), dictationResult(pair, scores))
            }
        }
    }

    @Test fun englishPhrasesFlagLostOrConflictingNamesWithoutGuessingASpelling() {
        for ((a, b) in listOf(
            "Check Supabase" to "Check Superbase",
            "Compare Dify and Coze" to "Compare Coze and Dify",
            "Compare Vite and Vitest" to "Compare Vite and Vite",
            "Check GraphQL" to "Check Graph Q L",
            "GraphQL schema" to "Graph Q L schema",
            "Try Pinecone" to "Try",
            "Look up foo_id" to "Look up foo_tid",
            "Use RelayX" to "Use RelayZ",
            "Check build.yaml" to "Check build.yml",
            "Read RFC" to "Read RSC",
            "check gRPC" to "check grpc",
            "Check Ｖｉｔｅ" to "Check Ｖｉｔｅｓｔ",
            "check R S C" to "check R P C",
            "check Q star" to "check Q S",
        )) {
            for (pair in listOf(listOf(a, b), listOf(b, a))) {
                assertEquals(pair.toString(), DictationResult(pair, true), dictationResult(pair, scores))
            }
        }
    }

    @Test fun englishFillerAndSentenceCapitalizationDoNotInterruptAnUnchangedName() {
        for ((a, b) in listOf(
            "Check Supabase" to "Please check Supabase.",
            "Check GraphQL now" to "Look at GraphQL now",
            "GraphQL response" to "a GraphQL response.",
            "Pinecone status" to "check Pinecone status",
            "Check Dify now." to "Check Dify now",
            "How is your day" to "how was your day",
            "Try the new tool" to "Try a new tool",
            "I think so" to "we think so",
            "How do I do this" to "How do we do this",
            "I am here" to "I am near",
        )) {
            for (pair in listOf(listOf(a, b), listOf(b, a))) {
                assertEquals(pair.toString(), DictationResult(pair, false), dictationResult(pair, scores))
            }
        }
    }

    @Test fun surroundingWordsDoNotForceReviewWhenTheUnlistedNameIsUnchanged() {
        for ((a, b) in listOf(
            "查下Vite" to "查一下Vite", "我用Coze" to "我用 Coze。",
            "看看 GraphQL 的说明" to "看一下GraphQL的说明",
            "how is your day" to "how was your day",
        )) {
            val pair = listOf(a, b)
            assertEquals(a, DictationResult(pair, false), dictationResult(pair, scores))
        }
        assertFalse(dictationResult(listOf("用Superbase看一下"), scores)!!.review)
    }

    @Test fun formatNamesAreLocalAndDoNotRewriteFilenamesOrOrdinaryChinese() {
        assertEquals(100, speechVocabulary.size)
        assertFalse("PDF" in speechVocabulary)
        for ((raw, formatted) in listOf(
            "请念一下p d f文件" to "请念一下PDF文件", "保存成p.n.g图片" to "保存成PNG图片",
            "导出mp四和mp三" to "导出MP4和MP3", "从w i f i传一下" to "从WiFi传一下",
            "导出c s v和x l s x" to "导出CSV和XLSX",
        )) {
            val result = dictationResult(listOf(raw), scores)!!
            assertEquals(formatted, result.suggestion?.text)
            assertEquals(listOf(raw), result.candidates)
            assertTrue(result.review)
        }
        for (raw in listOf(
            "报告.pdf", "archive/images/logo.png", "project.mp4", "url=wifi", "config.yaml",
            "拍三张照片", "读刀客的故事", "看看产品的用户体验", "查 git status 和 git log",
        )) assertNull(raw, standard.scan(raw).suggestion)
    }

    @Test fun codeIdentifiersLinksAndCredentialLikeStringsDoNotGetTitleCased() {
        val literal = listOf(
            "https://github.com/codex/api?token=mcp", "cli@example.com", "/usr/bin/codex", "E:\\work\\github\\codex",
            "api_key", "apiKey", "config.api", "mcp.json", ".github", "@github", "api-v1", "codex-5.3",
            "sk-codex-123", "ssh://git@github.com", "rapid", "myModelSDK", "脚本 `mcp api` 别改",
            "Cloud Code", "go", "code", "中端手机", "git clone https://github.com/example/repo",
            "codex --help", "adb shell pm list packages", "npm install openai", "x=codex",
            "sha256:api", "pkg:codex", "cd github", "https://example.test/path?codex", "https://host?q=1&api",
        )
        for (raw in literal) assertNull(raw, standard.scan(raw).suggestion)
        assertEquals("检查:API", standard.scan("检查:api").suggestion?.text)
        assertEquals("用 GitHub 查 `git hub`", standard.scan("用 git hub 查 `git hub`").suggestion?.text)
    }

    @Test fun personalTermsWorkWithoutFuzzyRewritingAndDoNotShadowOtherNames() {
        val terms = listOf(
            DictationTerm("Supabase", "苏帕贝斯"), DictationTerm("Supabase", "苏帕杯斯"),
            DictationTerm("Codex", "可戴克斯"), DictationTerm("OpenRouter"),
        )
        val local = DictationLexicon(terms)
        val raw = "用可戴克斯查苏帕贝斯和open router"
        assertNull(standard.scan(raw).suggestion)
        assertEquals("用Codex查Supabase和OpenRouter", local.scan(raw).suggestion?.text)
        assertEquals("查Supabase", local.scan("查苏帕杯斯").suggestion?.text)
        assertTrue(dictationResult(listOf("用甲方", "用 Supabase"), scores, local)!!.review)
        assertNull(local.scan("苏帕贝司").suggestion)
        assertNull(local.scan("用Supabase查OpenRouter").suggestion)
        assertNull(DictationTerm("C++", "西加加").errorWith(terms))
        assertNull(DictationTerm("C#", "西夏普").errorWith(terms))
        for (term in listOf(
            DictationTerm("github", "吉他"), DictationTerm("GitHub", "Codex"),
            DictationTerm("Something", "苏帕杯斯"), DictationTerm("Supabase", "苏帕贝斯"),
            DictationTerm("Tool", "批准"), DictationTerm("Tool", "不要"), DictationTerm("Tool", "发给"),
            DictationTerm("A"), DictationTerm("坏的"), DictationTerm("Ctrl\nA"),
            DictationTerm("A".repeat(4096)), DictationTerm("https://host/path"),
            DictationTerm("sk-"+"s".repeat(27)), DictationTerm("User", "13800000000"),
        )) assertTrue(term.spelling.take(15), term.errorWith(terms) != null)
    }

    @Test fun anExpandedSuggestionMayNeverOverflowOrReplaceTheRawMessage() {
        val local = DictationLexicon(listOf(DictationTerm("LongProductName", "这里")))
        val input = "这里".repeat(MAX_IMPORTED_DRAFT / 2)
        val result = dictationResult(listOf(input), null, local)!!
        assertNull(result.suggestion)
        assertEquals(listOf(input), result.candidates)
    }

    @Test fun accountIdentitySurvivesRefreshButIsolatesCloudUsersAndManualConnections() {
        val a = AccountSession(username="a", accessToken="token-a", deviceId="A")
        val key = requireNotNull(dictationOwner(a))
        assertEquals(key, dictationOwner(a.copy(accessToken="new", deviceId="B")))
        assertNotEquals(key, dictationOwner(a.copy(username="b")))
        assertNotEquals(key, dictationOwner(a.copy(cloudUrl="https://elsewhere.example")))
        assertNull(dictationOwner(a.copy(accessToken="")))
        assertNull(dictationOwner(null))
        val saved = DictationOptions(listOf(DictationTerm("Supabase", "苏帕贝斯")), true)
        val prefs = DictationProfile.read(context, key)
        try {
            assertTrue(prefs.persistent)
            assertTrue(prefs.save(saved))
            assertEquals(saved, DictationProfile.read(context, key).options)
            assertEquals(DictationOptions(), DictationProfile.read(context, dictationOwner(a.copy(username="b"))).options)
            val manual = DictationProfile.read(context, null)
            assertFalse(manual.persistent)
            assertTrue(manual.save(saved))
            assertEquals(DictationOptions(), DictationProfile.read(context, null).options)
            assertFalse(prefs.save(DictationOptions(List(MAX_PERSONAL_TERMS + 1) { DictationTerm("Tool$it") })))
            assertEquals(saved, prefs.options)
        } finally {
            assertTrue(prefs.save(DictationOptions()))
        }
        assertEquals(DictationOptions(), DictationProfile.read(context, key).options)
    }

    @Test fun invalidSavedInputIsIgnoredAndSaveErrorsDoNotReplaceTheActiveList() {
        val settings = context.getSharedPreferences("flux_dictation", Context.MODE_PRIVATE)
        settings.edit().putString("words_v1_a", "invalid").apply()
        assertEquals(DictationOptions(), DictationProfile.read(context, "a").options)
        settings.edit().putString("words_v1_a", """{"words":[["Tool","允许"],["Tool","图欧"]]}""").apply()
        assertEquals(listOf(DictationTerm("Tool", "图欧")), DictationProfile.read(context, "a").options.terms)
        settings.edit().clear().apply()
        val unavailable = DictationProfile { error("offline") }
        assertFalse(unavailable.save(DictationOptions(listOf(DictationTerm("Example")))))
        assertEquals(DictationOptions(), unavailable.options)
    }

    @Test fun onlyTheFixedVocabularyIsOfferedToTheRecognitionService() {
        val profile = DictationLexicon(listOf(DictationTerm("ExampleTools", "我的图欧")))
        val contract = SystemDictation(profile, switchLanguages=true)
        val request = contract.createIntent(context, Unit)
        assertFalse(request.hasExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_SWITCH))
        val words = request.getStringArrayListExtra(RecognizerIntent.EXTRA_BIASING_STRINGS)
        assertEquals(speechVocabulary, words)
        assertTrue(words!!.containsAll(listOf("Codex", "MCP", "SDK", "CLI", "GitHub", "GitHub Actions", "New API")))
        assertFalse(words.any { it.contains("ExampleTools") || it.contains("图欧") })
        val heard = Intent().putStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS, arrayListOf("查我的图欧"))
        assertEquals("查ExampleTools", contract.parseResult(Activity.RESULT_OK, heard)?.suggestion?.text)
    }

    @Test @Config(sdk = [34]) fun android14LanguageSwitchIsExplicitAndNeverAutomaticallyDownloadsAnything() {
        val plain = SystemDictation().createIntent(context, Unit)
        assertFalse(plain.hasExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_SWITCH))
        assertFalse(plain.hasExtra(RecognizerIntent.EXTRA_LANGUAGE))
        val enabled = SystemDictation(switchLanguages=true).createIntent(context, Unit)
        assertEquals(RecognizerIntent.ACTION_RECOGNIZE_SPEECH, enabled.action)
        val languages = requireNotNull(enabled.getStringArrayListExtra(RecognizerIntent.EXTRA_LANGUAGE_SWITCH_ALLOWED_LANGUAGES))
        assertEquals(2, languages.size)
        assertEquals(languages.first(), enabled.getStringExtra(RecognizerIntent.EXTRA_LANGUAGE))
        assertEquals(RecognizerIntent.LANGUAGE_SWITCH_HIGH_PRECISION, enabled.getStringExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_SWITCH))
        assertEquals(listOf("zh-TW","en-US"), dictationLanguages(Locale.TAIWAN))
        assertEquals(listOf("zh-CN","en-GB"), dictationLanguages(Locale.UK))
        assertEquals(listOf("zh-CN","en-US"), dictationLanguages(Locale.JAPAN))
    }
}
