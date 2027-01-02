package top.qiuli55.flux.mobile.ui.v2

import android.app.Activity
import android.content.Intent
import android.content.pm.ShortcutManager
import android.net.Uri
import android.speech.RecognizerIntent
import android.text.SpannableString
import androidx.compose.runtime.snapshots.Snapshot
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.MainActivity

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33])
class DraftIntakeTest {
    // Pure inbox tests have no window / recomposer. Do not leave writes enqueued on
    // the previous Robolectric UI test's global dispatcher after its looper is reset.
    private fun withInboxState(block: () -> Unit) {
        val state = Snapshot.takeMutableSnapshot()
        try {
            state.enter(block)
        } finally {
            state.dispose()
        }
    }

    private fun share(text: String = "选中的内容") = Intent(Intent.ACTION_SEND)
        .setType("text/plain").putExtra(Intent.EXTRA_TEXT, text)

    @Test fun shareAndSelectionPreserveLiteralContentOnly() {
        assertEquals("行一\n  行二", share("行一\n  行二").sharedDraftText())
        val text = "https://example.org/文章?x=1&y=2"
        val selected = Intent(Intent.ACTION_PROCESS_TEXT).setType("text/plain; charset=UTF-8")
            .putExtra(Intent.EXTRA_TEXT, "ignore").putExtra(Intent.EXTRA_PROCESS_TEXT, SpannableString(text))
        assertEquals(text, selected.sharedDraftText())
        assertEquals("flux://auth?code=example", share("flux://auth?code=example").sharedDraftText())
    }

    @Test fun rejectsFilesMalformedExtrasReplayAndRedirects() {
        listOf(
            share().setType("image/jpeg"), share().setType("text/html"),
            share().putExtra(Intent.EXTRA_STREAM, Uri.parse("content://sample/photo")),
            share().putExtra(Intent.EXTRA_TEXT, 15),
            share().setAction(Intent.ACTION_SEND_MULTIPLE), share().setAction(Intent.ACTION_VIEW),
            share().setDataAndType(Uri.parse("flux://auth?code=not-a-login"), "text/plain"),
            share().addFlags(Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY),
            share(""), share("  \n"), share("x\u0000y"), share("a".repeat(8001)),
        ).forEach { assertNull(it.sharedDraftText()) }
    }

    @Test fun suggestionsRequireTheCurrentChatAndNeverReplaceAnIncomingShare() = withInboxState {
        val inbox = DraftInbox()
        assertFalse(inbox.suggest(null, "不要丢失"))
        inbox.route("account", "node", "one")
        assertFalse(inbox.suggest("two", "旧对话"))
        assertFalse(inbox.suggest("one", "\u0000"))
        assertFalse(inbox.suggest("one", "w".repeat(8001)))
        assertTrue(inbox.offer(share("外部文字")))
        assertFalse(inbox.suggest("one", "卡片文字"))
        assertEquals("外部文字", inbox.pending?.text)
        inbox.discard(requireNotNull(inbox.pending))
        assertTrue(inbox.suggest("one", "卡片文字"))
        val pending = requireNotNull(inbox.pending)
        assertTrue(pending.fromCard)
        inbox.route("account", "node", "two")
        assertNull(inbox.consume(pending, "two", ""))
        assertNull(inbox.pending)
    }

    @Test fun appendPreservesFormattingAndRejectsOverflow() {
        assertEquals("旧草稿\n新内容", appendDraftText("旧草稿", "新内容"))
        assertEquals("草稿\n  缩进", appendDraftText("草稿\n", "  缩进"))
        assertEquals("草稿\n\n引用", appendDraftText("草稿", "\n\n引用"))
        assertEquals(8000, appendDraftText("", "a".repeat(8000))?.length)
        assertNull(appendDraftText("a", "b".repeat(7999)))
        assertNull(appendDraftText("旧草稿", " \n"))
    }

    @Test fun coldLaunchWaitsForAnExplicitTargetAndConsumesOnlyOnce() = withInboxState {
        val inbox = DraftInbox()
        assertTrue(inbox.offer(share()))
        val first = requireNotNull(inbox.pending)
        assertNull(inbox.consume(first, null, ""))
        inbox.route("user", "node", null)
        assertNull(inbox.consume(first, "new", ""))
        inbox.route("user", "node", "new")
        assertNull(inbox.consume(first, "other", ""))
        assertNull(inbox.consume(first, "new", "a".repeat(8000)))
        assertEquals("原文\n选中的内容", inbox.consume(first, "new", "原文"))
        assertNull(inbox.pending)
        assertNull(inbox.consume(first, "new", ""))
    }

    @Test fun oldConfirmationCannotConsumeOrDismissIdenticalReplacement() = withInboxState {
        val inbox = DraftInbox()
        inbox.route("a", "one", "123")
        inbox.offer(share())
        val first = requireNotNull(inbox.pending)
        inbox.offer(share())
        inbox.discard(first)
        assertNull(inbox.consume(first, "123", ""))
        assertEquals("选中的内容", inbox.consume(requireNotNull(inbox.pending), "123", ""))
    }

    @Test fun discardOnLogoutOwnerNodeOrTaskSwitchInvalidReplacementAndExpiry() = withInboxState {
        var now = 10L
        val inbox = DraftInbox { now }
        inbox.route("a", "one", "123")
        inbox.offer(share())
        inbox.route("b", "one", "123")
        assertNull(inbox.pending)
        inbox.offer(share())
        inbox.route("b", "two", "123")
        assertNull(inbox.pending)
        inbox.offer(share())
        inbox.route("b", "two", "124")
        assertNull(inbox.pending)
        inbox.offer(share())
        inbox.clearSession()
        assertNull(inbox.pending)
        inbox.route("c", "one", "125")
        inbox.offer(share())
        assertFalse(inbox.offer(share(" ")))
        assertNull(inbox.pending)
        inbox.offer(share())
        val late = requireNotNull(inbox.pending)
        now += SHARE_LIFETIME_MS
        assertEquals(0L, inbox.remaining(late))
        assertNull(inbox.consume(late, "125", ""))
    }

    @Test fun launcherOnlyNavigatesAndPublishesTwoStableEntries() {
        val context = RuntimeEnvironment.getApplication()
        val service = requireNotNull(context.getSystemService(ShortcutManager::class.java))
        publishChatShortcuts(context)
        publishChatShortcuts(context)
        val shortcuts = service.dynamicShortcuts
        assertEquals(setOf("new_chat", "assistant"), shortcuts.map { it.id }.toSet())
        assertEquals(2, shortcuts.size)
        for (item in ChatShortcut.entries) {
            val shortcut = shortcuts.single { it.id == item.id }
            val intent = requireNotNull(shortcut.intent)
            assertEquals(MainActivity::class.java.name, intent.component?.className)
            assertNull(intent.data)
            assertNull(intent.clipData)
            assertTrue(intent.extras?.isEmpty != false)
            assertEquals(0, intent.flags and Intent.FLAG_ACTIVITY_CLEAR_TASK)
            assertEquals(item, ChatShortcut.from(context, intent))
            assertNull(ChatShortcut.from(context, Intent(intent).setData(Uri.parse("flux://auth"))))
            assertNull(ChatShortcut.from(context, Intent(intent).addFlags(Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY)))
        }
        assertNull(ChatShortcut.from(context, share()))
        assertNull(ChatShortcut.from(context, Intent(Intent.ACTION_VIEW)))
    }

    @Test fun shortcutsDoNotDisplaceAnUnconfirmedShareOrSurviveAccountChanges() = withInboxState {
        val inbox = DraftInbox()
        inbox.requestShortcut(ChatShortcut.NEW)
        assertEquals(ChatShortcut.NEW, inbox.takeShortcut())
        assertNull(inbox.takeShortcut())
        inbox.route("account", "one", null)
        inbox.requestShortcut(ChatShortcut.ASSISTANT)
        inbox.route("account", "two", null)
        assertNull(inbox.takeShortcut())
        inbox.requestShortcut(ChatShortcut.NEW)
        inbox.clearSession()
        assertNull(inbox.takeShortcut())
        inbox.requestShortcut(ChatShortcut.NEW)
        inbox.offer(share())
        inbox.requestShortcut(ChatShortcut.ASSISTANT)
        assertNull(inbox.takeShortcut())
        assertEquals("选中的内容", inbox.pending?.text)
    }

    @Test @Config(sdk = [27]) fun earlierSystemRecognizersKeepThePlainIntent() {
        val intent = SystemDictation().createIntent(RuntimeEnvironment.getApplication(), Unit)
        assertFalse(intent.hasExtra("android.speech.extra.BIASING_STRINGS"))
        assertTrue(intent.getBooleanExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, false))
    }

    @Test fun systemRecognizerReceivesNoDraftAndIgnoresCancellation() {
        val contract = SystemDictation()
        val intent = contract.createIntent(RuntimeEnvironment.getApplication(), Unit)
        assertEquals(RecognizerIntent.ACTION_RECOGNIZE_SPEECH, intent.action)
        assertTrue(intent.getBooleanExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, false))
        assertNull(intent.data)
        assertNull(intent.clipData)
        assertNull(intent.getStringExtra(Intent.EXTRA_TEXT))
        assertNull(contract.parseResult(Activity.RESULT_OK, null))
        val results = Intent().putStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS, arrayListOf("", " 第一条 ", "候选"))
        assertNull(contract.parseResult(Activity.RESULT_CANCELED, results))
        assertEquals(3, intent.getIntExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 0))
        val terms = intent.getStringArrayListExtra(RecognizerIntent.EXTRA_BIASING_STRINGS).orEmpty()
        assertTrue(terms.containsAll(listOf("Flux", "Codex", "Claude Code", "上下文", "终端", "日志")))
        assertEquals(terms.distinct(), terms)
        assertFalse(terms.any { it in listOf("停", "停止", "确认", "同意", "允许", "删除", "取消任务") })
        assertFalse(intent.getBooleanExtra(RecognizerIntent.EXTRA_ENABLE_BIASING_DEVICE_CONTEXT, false))
        assertEquals(DictationResult(listOf("第一条", "候选"), true), contract.parseResult(Activity.RESULT_OK, results))
        results.putExtra(RecognizerIntent.EXTRA_CONFIDENCE_SCORES, floatArrayOf(.1f, .96f, .56f))
        assertEquals(DictationResult(listOf("第一条", "候选"), false), contract.parseResult(Activity.RESULT_OK, results))
    }

    @Test fun ignoresOnlyExplicitNoSpeechLabelsAndDoesNotPromoteASpeculativeCommand() {
        for (label in listOf("[笑声]", "（清嗓声）", "(clears throat)", "[SNEEZING]", "【提示音】", "[ Laughter ]")) {
            assertNull(dictationResult(listOf(label, "取消任务"), floatArrayOf(.1f, .99f)))
            assertEquals(listOf("继续"), dictationResult(listOf("继续", label), null)?.candidates)
        }
        for (phrase in listOf("打喷嚏", "查一下咳嗽", "[笑声] 然后继续", "笑声怎么过滤")) {
            assertEquals(phrase, dictationResult(listOf(phrase), null)?.candidates?.single())
        }
    }

    @Test fun bareCoughCannotInsertItselfOrRecommendAnUnrelatedCommand() {
        for (text in listOf("咳咳", "咳、咳。", "咳 咳咳", "咳咳……")) {
            for (scores in listOf(null, floatArrayOf(.98f, .13f))) {
                assertEquals(
                    DictationResult(listOf(text), true),
                    dictationResult(listOf(text, "批准发布"), scores),
                )
            }
        }
        assertNull(dictationResult(listOf("（咳咳）", "同意"), null))
        for (sentence in listOf("咳咳，我想问一下", "咳嗽", "为什么会咳咳两声", "咳咳声怎么过滤")) {
            assertEquals(DictationResult(listOf(sentence), false), dictationResult(listOf(sentence), null))
        }
    }

    @Test fun competingDevelopmentTargetsAndDroppedDurationsOverrideScoreGaps() {
        for ((a, b) in listOf(
            "终端" to "中端",
            "去终端看一下" to "去中端看一下",
            "查看日志" to "查看日子",
            "给 Codex" to "给 Claude",
            "把项目发到 GitHub" to "把项目发到 GitLab",
            "把仓库里的文件读一遍" to "把仓库里的文档读一遍",
            "先查日志再查终端" to "先查终端再查日志",
            "计时三分钟" to "计时",
            "等十秒" to "等一下",
            "一个小时后提醒" to "提醒",
            "预算二十元" to "预算",
            "同意？" to "同意！",
            "执行 git add ." to "执行 git add",
        )) {
            for (pair in listOf(listOf(a, b), listOf(b, a))) {
                assertEquals(DictationResult(pair, true), dictationResult(pair, floatArrayOf(.98f, .13f)))
            }
        }
    }

    @Test fun normalConversationIsNotBlockedByAnUnchangedProductOrAnOrdinaryCount() {
        for ((a, b) in listOf(
            "去终端看看" to "去终端看一看",
            "查下日志" to "查一下日志",
            "说个故事" to "说一个故事",
            "查一下上海天气" to "查下上海天气",
            "我有一个小问题" to "我有个小问题",
        )) {
            val choices = listOf(a, b)
            assertEquals(DictationResult(choices, false), dictationResult(choices, floatArrayOf(.98f, .13f)))
        }
    }

    @Test fun missingScoresDoNotRequireChoosingBetweenIdenticalCasualChineseSentences() {
        for ((a, b) in listOf(
            "周末去图书馆" to "周末去图书馆。",
            "明天有空吗？" to "明天有空吗",
            "最近怎么样呢" to "最近怎么样呢？",
        )) {
            for (pair in listOf(listOf(a, b), listOf(b, a))) {
                assertEquals(DictationResult(pair, false), dictationResult(pair, null))
            }
        }
        for (pair in listOf(
            listOf("同意", "同意。"), listOf("同意？", "同意！"),
            listOf("给 Codex", "给 Codex。"), listOf("foo", "foo."),
            listOf("我先看看", "我再看看"), listOf("你来", "你来？"),
            listOf("查一下", "查一下。", "删除"),
        )) {
            assertEquals(DictationResult(pair, true), dictationResult(pair, null))
        }
        val low = listOf("周末去图书馆", "周末去图书馆。")
        assertTrue(dictationResult(low, floatArrayOf(.2f, .12f))!!.review)
    }

    @Test fun highScoresCannotHideAChangedDayOrDroppedTimeRange() {
        val scores = floatArrayOf(.98f, .15f)
        for ((a, b) in listOf(
            "会议改到明天" to "会议改到后天",
            "查周一的日志" to "查周二的日志",
            "明天上午有空吗" to "明天下午有空吗",
            "下午三点到四点有空吗" to "下午有空吗",
            "周五和周六的安排" to "周六和周五的安排",
            "后天下午三点半" to "后天下午三点",
            "先别改日历" to "先改日历",
        )) {
            assertTrue(a, dictationResult(listOf(a, b), scores)!!.review)
            assertTrue(b, dictationResult(listOf(b, a), scores)!!.review)
        }
        assertFalse(dictationResult(listOf("周末查下天气", "周末查一下天气"), scores)!!.review)
        assertFalse(dictationResult(listOf("我们喝点水吧", "我们喝口水吧"), scores)!!.review)
    }

    @Test fun highlightsRespectTextBoundariesEvenWithRepeatedWords() {
        fun changed(a: String, b: String) = dictationDifference(a, b)?.let { a.substring(it) }
        assertEquals("明", changed("会议改在明天", "会议改在后天"))
        assertEquals("不要", changed("不要停止任务", "停止任务"))
        assertNull(changed("停止任务", "不要停止任务"))
        assertEquals("又", changed("又又又", "又又"))
        assertEquals("🙂", changed("你好🙂今天", "你好🙃今天"))
        assertEquals("e\u0301", changed("cafe\u0301", "cafe"))
        assertNull(changed("同一句", "同一句"))
    }

    @Test fun confidentDictationSkipsTrivialLeadInsButChecksTheFullRequest() {
        fun checkPair(a: String, b: String, review: Boolean, next: Float = .12f) {
            val phrases = listOf(a, b)
            assertEquals(DictationResult(phrases, review), dictationResult(phrases, floatArrayOf(.96f, next)))
        }
        checkPair("行，只用 2 个线程，不要写入。", "请只用 2 个线程，不要写入", false)
        checkPair("行，只用 2 个线程", "请只用 2 个线程", true, .91f)
        checkPair("行，只用 2 个线程，不要写入", "请只用 2 个线程，要写入", true)
        checkPair("请只看第 1 条", "行，只看第 2 条", true)
        checkPair("同意", "重议", true)
        checkPair("打开项目", "打开设置", true)
        checkPair("发给小林", "发给小琳", true)
        checkPair("执行 buildA", "执行 builda", true)
        checkPair("再做两次", "再做三次", true)
        checkPair("第一条", "第二条", true)
        checkPair("我想听一个故事", "我想听个故事", false)
        checkPair("请只读这个文件", "请读写这个文件", true)
        checkPair("行，只读这个文件", "请只读这个文件", false)
        checkPair("继续之前的任务", "暂停之前的任务", true)
    }

    @Test fun recognizerUsesConfidenceForReviewOnlyAndPreservesActualSpeech() {
        assertNull(dictationResult(listOf("...", "停止当前任务"), null))
        assertNull(dictationResult(listOf(null, " [咳嗽] ", "停止"), floatArrayOf(.1f, .2f, .96f)))
        assertNull(dictationResult(listOf("x".repeat(MAX_IMPORTED_DRAFT + 1)), null))
        assertNull(dictationResult(listOf("x\u0000y"), null))
        assertEquals(DictationResult(listOf("查一下咳嗽"), false), dictationResult(listOf("查一下咳嗽"), null))
        assertEquals(DictationResult(listOf("好"), true), dictationResult(listOf("好"), floatArrayOf(.2f)))
        assertEquals(DictationResult(listOf("停"), false), dictationResult(listOf("停", " 停 "), floatArrayOf(-1f)))
        for (phrases in listOf(
            listOf("停止朗读", "停止任务"), listOf("停", "不要停"), listOf("关闭", "完毕"), listOf("发给2号", "发给3号"),
            listOf("Stop", "Don't stop"), listOf("允许", "拒绝"),
        )) {
            assertEquals(DictationResult(phrases, true), dictationResult(phrases, floatArrayOf(.99f, .1f)))
        }
        val choices = listOf("停止任务", "停止朗读", "听", "听写")
        for (scores in listOf(floatArrayOf(.93f, .9f, .5f), floatArrayOf(.98f), floatArrayOf(Float.NaN, .1f))) {
            assertEquals(DictationResult(choices.take(3), true), dictationResult(choices, scores))
        }
    }
}
