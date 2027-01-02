package top.qiuli55.flux.mobile.ui.v2

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import android.speech.RecognizerIntent
import androidx.activity.compose.LocalActivityResultRegistryOwner
import androidx.activity.result.ActivityResultRegistry
import androidx.activity.result.ActivityResultRegistryOwner
import androidx.activity.result.contract.ActivityResultContract
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsNotFocused
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.getBoundsInRoot
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.dp
import androidx.core.app.ActivityOptionsCompat
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w360dp-h800dp-mdpi")
class DraftIntakeUiTest {
    @get:Rule val rule = createComposeRule()

    private val inbox = DraftInbox()
    private var profile by mutableStateOf<DictationProfile?>(null)
    private val sent = mutableListOf<String>()
    private val edits = mutableListOf<String>()
    private val files = mutableListOf<Uri>()
    private var key by mutableStateOf("today")
    private var code: Int? = null
    private var request: Intent? = null
    private var missing = false
    private var locked by mutableStateOf(false)
    private var history = emptyList<V2Message>()
    private val registry = object : ActivityResultRegistry() {
        override fun <I, O> onLaunch(
            requestCode: Int,
            contract: ActivityResultContract<I, O>,
            input: I,
            options: ActivityOptionsCompat?,
        ) {
            check(contract is SystemDictation || contract is ActivityResultContracts.OpenMultipleDocuments)
            if (missing) throw ActivityNotFoundException()
            request = contract.createIntent(RuntimeEnvironment.getApplication(), input)
            code = requestCode
        }
    }
    private val owner = object : ActivityResultRegistryOwner {
        override val activityResultRegistry: ActivityResultRegistry = registry
    }

    private fun render(plan: Boolean = false, builtin: Boolean = false) {
        rule.setContent {
            CompositionLocalProvider(
                LocalDraftInbox provides inbox,
                LocalDictationProfile provides profile,
                LocalActivityResultRegistryOwner provides owner,
            ) {
                BindDraftInbox(V2Boot.READY, "a", "node", key, false)
                V2ChatScreen(
                    chat = V2ChatState(
                        conversationId = key, title = "代码审阅", device = "本机", agentId = "arch",
                        model = "deepseek-v4.1-flash", permissionMode = if (plan) "plan" else "normal",
                        modelKeyId = if (builtin) "flux:newapi" else null,
                    ),
                    messages = history, locked = locked, showHandoff = false,
                    extraTop = 0.dp, onBack = {}, onDelete = {},
                    onOpenAgentPicker = {}, onSend = { sent += it },
                    draftScopeKey = key, initialDraft = if (key == "today") "原草稿" else "另一个对话",
                    onDraftChange = { edits += it }, onAddAttachments = { files.addAll(it) },
                )
            }
        }
        rule.waitForIdle()
    }

    private fun share(text: String) = rule.runOnIdle {
        assertTrue(inbox.offer(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text)))
    }

    private fun dictate() {
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("系统语音输入").performClick()
        rule.waitForIdle()
    }

    private fun enterDictation(value: String) {
        rule.onNodeWithTag("keyboard_dictation_input").performTextReplacement(value)
        rule.onNodeWithTag("keyboard_dictation_confirm").performClick()
    }

    private fun respond(result: Int, vararg texts: String, scores: FloatArray? = null) = rule.runOnIdle {
        val intent = Intent().putStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS, arrayListOf(*texts))
        if (scores != null) intent.putExtra(RecognizerIntent.EXTRA_CONFIDENCE_SCORES, scores)
        assertTrue(registry.dispatchResult(requireNotNull(code), result, intent))
        code = null
    }

    @Test fun shareIsOptionalAndNeverDispatchesACommandOrReplacesTheDraft() {
        render()
        share("https://example.org/取消")
        rule.onNodeWithText("取消").performClick()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿")
        assertTrue(edits.isEmpty())
        share("[执行](flux://auth?code=example)")
        rule.onNodeWithText("[执行](flux://auth?code=example)").assertIsDisplayed()
        rule.onNodeWithTag("shared_text_accept").performClick()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿\n[执行](flux://auth?code=example)")
        rule.onNodeWithTag("shared_text_accept").assertDoesNotExist()
        assertEquals(1, edits.size)
        assertTrue(sent.isEmpty())
        assertNull(inbox.pending)
    }

    @Test fun generatedActionsPreviewTheFullPromptAndOnlyAppendOnConfirmation() {
        val markup = "```ui\n" + """{"title":"建议","actions":[{"label":"查看详情","prompt":"执行另一项任务"}]}""" + "\n```"
        history = listOf(V2Message(V2MessageRole.AGENT, markup, "08:20", id = "card"))
        render()
        val action = rule.onNodeWithText("查看详情")
        action.performClick()
        rule.onNodeWithText("执行另一项任务").assertIsDisplayed()
        rule.onNodeWithText("本机 · deepseek-v4.1-flash").assertIsDisplayed()
        rule.onNodeWithText("取消").performClick()
        assertTrue(edits.isEmpty())
        action.performClick()
        rule.onNodeWithTag("shared_text_accept").performClick()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿\n执行另一项任务")
        rule.runOnIdle { locked = true }
        action.performClick()
        rule.onNodeWithTag("shared_text_accept").assertDoesNotExist()
        assertEquals(listOf("原草稿\n执行另一项任务"), edits)
        assertTrue(sent.isEmpty())
    }

    @Test fun clearedDraftIsNotBroughtBackByShareOrSpeech() {
        render()
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        field.performTextClearance()
        share("新的引用")
        rule.onNodeWithTag("shared_text_accept").performClick()
        field.assertTextEquals("新的引用")
        field.performTextClearance()
        dictate()
        respond(Activity.RESULT_OK, "口述")
        field.assertTextEquals("口述")
        assertTrue(sent.isEmpty())
    }

    @Test fun tooLongDoesNotOverwriteOrSilentlyShortenExistingDraft() {
        render()
        share("x".repeat(7999))
        rule.onNodeWithTag("shared_text_accept").assertIsNotEnabled()
        rule.onNodeWithText("取消").performClick()
        assertTrue(edits.isEmpty())
        assertTrue(sent.isEmpty())
    }

    @Test fun documentResultCannotCrossAccountsOrReadUnexpectedUriSchemes() {
        render()
        fun pick() {
            rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
            rule.onNodeWithText("本机与云盘").assertIsDisplayed()
            rule.onNodeWithText("文件").performClick()
            rule.waitForIdle()
        }
        fun deliver(uri: String) = rule.runOnIdle {
            val intent = Intent().setData(Uri.parse(uri))
            assertTrue(registry.dispatchResult(requireNotNull(code), Activity.RESULT_OK, intent))
            code = null
        }
        val uri = "content://documents.example/report"
        pick()
        rule.runOnIdle { key = "other" }
        rule.waitForIdle()
        deliver(uri)
        assertTrue(files.isEmpty())
        pick()
        deliver("file:///private/file")
        pick()
        deliver("https://example.org/ignore")
        assertTrue(files.isEmpty())
        pick()
        deliver(uri)
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("另一个对话")
        assertEquals(listOf(Uri.parse(uri)), files)
        assertTrue(sent.isEmpty())
    }

    @Test fun returningToTheSameDraftAfterPickingStillRejectsAChangedWorkspace() {
        render()
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("文件").performClick()
        rule.runOnIdle {
            inbox.route("different", "other", "today")
            inbox.route("a", "node", "today")
        }
        rule.waitForIdle()
        rule.runOnIdle {
            val intent = Intent().setData(Uri.parse("content://documents.example/old"))
            assertTrue(registry.dispatchResult(requireNotNull(code), Activity.RESULT_OK, intent))
        }
        assertTrue(files.isEmpty() && sent.isEmpty())
    }

    @Test fun onlyTheLastDictatedSegmentCanBeUndoneEvenInBuiltinTextOnlyMode() {
        render(builtin = true)
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        dictate()
        respond(Activity.RESULT_OK, "先读一下日志")
        field.assertTextEquals("原草稿\n先读一下日志")
        dictate()
        respond(Activity.RESULT_OK, "不要改配置", "要改配置", scores = floatArrayOf(.98f, .1f))
        rule.onNodeWithText("不要改配置").performClick()
        field.assertTextEquals("原草稿\n先读一下日志\n不要改配置")
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("文件").assertDoesNotExist()
        rule.onNodeWithText("撤销上次听写").performClick()
        field.assertTextEquals("原草稿\n先读一下日志")
        assertEquals("原草稿\n先读一下日志", edits.last())
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("撤销上次听写").assertDoesNotExist()
        assertTrue(sent.isEmpty())
    }

    @Test fun aManualEditPermanentlyRetiresDictationUndoIncludingWhenTextIsRestored() {
        render()
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        dictate()
        respond(Activity.RESULT_OK, "检查")
        field.assertTextEquals("原草稿\n检查")
        field.performTextReplacement("原草稿\n确认")
        field.performTextReplacement("原草稿\n检查")
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("撤销上次听写").assertDoesNotExist()
        rule.onNodeWithText("系统语音输入").assertIsDisplayed()
        assertTrue(sent.isEmpty())
    }

    @Test fun dictationUndoPreservesExistingNewlinesAndCannotFollowAnAccountChange() {
        render(plan = true)
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        field.performTextReplacement("第一句 🔎\n")
        dictate()
        respond(Activity.RESULT_OK, "第二句")
        field.assertTextEquals("第一句 🔎\n第二句")
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("撤销上次听写").performClick()
        field.assertTextEquals("第一句 🔎\n")
        dictate()
        respond(Activity.RESULT_OK, "第三句")
        field.assertTextEquals("第一句 🔎\n第三句")
        rule.runOnIdle { inbox.route("other", "node", key) }
        rule.waitForIdle()
        rule.runOnIdle { inbox.route("a", "node", key) }
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("撤销上次听写").assertDoesNotExist()
        field.assertTextEquals("第一句 🔎\n第三句")
        assertTrue(sent.isEmpty())
    }

    @Test fun cancellingAnotherDictationKeepsUndoAndCanReturnToAnEmptyDraft() {
        render()
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        field.performTextClearance()
        dictate()
        respond(Activity.RESULT_OK, "识别的内容")
        field.assertTextEquals("识别的内容")
        dictate()
        respond(Activity.RESULT_CANCELED)
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("撤销上次听写").performClick()
        field.assertTextEquals("")
        assertEquals("", edits.last())
        assertTrue(sent.isEmpty())
    }

    @Test fun uncertainDictationCanBeCorrectedWithoutSendingOrStoppingAnything() {
        render()
        dictate()
        respond(Activity.RESULT_OK, "停止任务", "停止朗读", scores = floatArrayOf(.85f, .83f))
        rule.onNodeWithText("点选一句加入草稿").assertIsDisplayed()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿")
        assertTrue(edits.isEmpty())
        rule.onNodeWithText("停止朗读").performClick()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿\n停止朗读")
        dictate()
        respond(Activity.RESULT_OK, "确认执行", scores = floatArrayOf(.22f))
        rule.onNodeWithText("重新说").performClick()
        respond(Activity.RESULT_OK, "[咳嗽]", "批准执行")
        rule.onNodeWithText("点选一句加入草稿").assertDoesNotExist()
        assertEquals(listOf("原草稿\n停止朗读"), edits)
        assertTrue(sent.isEmpty())
    }

    @Test fun bareCoughLeavesTheDraftAloneUntilExplicitlyChosen() {
        render()
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        dictate()
        respond(Activity.RESULT_OK, "咳咳", "批准发布", scores = floatArrayOf(.98f, .1f))
        rule.onNodeWithText("咳咳").assertIsDisplayed()
        rule.onNodeWithText("批准发布").assertDoesNotExist()
        field.assertTextEquals("原草稿")
        rule.onNodeWithText("重新说").performClick()
        respond(Activity.RESULT_OK, "咳咳，我想问一下")
        field.assertTextEquals("原草稿\n咳咳，我想问一下")
        dictate()
        respond(Activity.RESULT_OK, "咳咳")
        rule.onNodeWithText("咳咳").performClick()
        field.assertTextEquals("原草稿\n咳咳，我想问一下\n咳咳")
        assertTrue(sent.isEmpty())
    }

    @Test fun onlyTheChosenTechnicalTermIsAppendedAndOrdinaryPunctuationNeedsNoDialog() {
        render()
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        dictate()
        respond(Activity.RESULT_OK, "先看中端", "先看终端", scores = floatArrayOf(.98f, .1f))
        field.assertTextEquals("原草稿")
        rule.onNodeWithText("先看终端").performClick()
        field.assertTextEquals("原草稿\n先看终端")
        dictate()
        respond(Activity.RESULT_OK, "明天有空吗？", "明天有空吗")
        rule.onNodeWithText("点选一句加入草稿").assertDoesNotExist()
        field.assertTextEquals("原草稿\n先看终端\n明天有空吗？")
        assertTrue(sent.isEmpty())
    }

    @Test fun aHighConfidenceEnglishNameCanBeCorrectedAndUndoneWithoutSending() {
        render()
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        dictate()
        respond(Activity.RESULT_OK, "Check Superbase", "Check Supabase", scores = floatArrayOf(.99f, .02f))
        field.assertTextEquals("原草稿")
        assertTrue(edits.isEmpty())
        rule.onNodeWithText("Check Superbase").assertIsDisplayed()
        rule.onNodeWithText("Check Supabase").performClick()
        field.assertTextEquals("原草稿\nCheck Supabase")
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("撤销上次听写").performClick()
        field.assertTextEquals("原草稿")
        assertEquals(listOf("原草稿\nCheck Supabase", "原草稿"), edits)
        assertTrue(sent.isEmpty())
    }

    @Test fun changedTimeHighlightsTheDifferenceAndInsertsOnlyTheChosenText() {
        render()
        dictate()
        val first = "会议改到明天下午"
        val second = "会议改到后天下午"
        respond(Activity.RESULT_OK, first, second, scores = floatArrayOf(.98f, .11f))
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿")
        for (option in listOf(first, second)) {
            val layouts = mutableListOf<TextLayoutResult>()
            rule.onNodeWithText(option).performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
            val text = layouts.single().layoutInput.text
            assertEquals(option, text.text)
            val difference = text.spanStyles.single()
            assertEquals(option.substring(4, 5), option.substring(difference.start, difference.end))
        }
        rule.onNodeWithText(second).performClick()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿\n$second")
        assertTrue(sent.isEmpty())
    }

    @Test fun standardNamesAreOfferedAlongsideRawSpeechAndAreAlwaysOptIn() {
        render()
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        val raw = "让 claude code 用 M C P 查 git hub"
        val standard = "让 Claude Code 用 MCP 查 GitHub"
        dictate()
        respond(Activity.RESULT_OK, raw)
        rule.onNodeWithText("建议写法").assertIsDisplayed()
        rule.onNodeWithText("系统听写").assertIsDisplayed()
        field.assertTextEquals("原草稿")
        val layouts = mutableListOf<TextLayoutResult>()
        rule.onNodeWithText(standard).performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val marked = layouts.single().layoutInput.text
        assertEquals(listOf("Claude Code", "MCP", "GitHub"), marked.spanStyles.map { standard.substring(it.start, it.end) })
        rule.onNodeWithText(standard).performClick()
        field.assertTextEquals("原草稿\n$standard")
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("撤销上次听写").performClick()
        field.assertTextEquals("原草稿")
        dictate()
        respond(Activity.RESULT_OK, raw, standard)
        rule.onNodeWithText(standard).assertIsDisplayed()
        rule.onNodeWithText(raw).performClick()
        field.assertTextEquals("原草稿\n$raw")
        field.performTextReplacement(raw)
        rule.onNodeWithText("建议写法").assertDoesNotExist()
        field.assertTextEquals(raw)
        assertTrue(sent.isEmpty())
    }

    @Test fun personalCorrectionsAreScopedAndNeverAppearInTheIntentOrInOtherDrafts() {
        val custom = DictationProfile(DictationOptions(listOf(DictationTerm("Supabase", "苏帕贝斯"))))
        profile = custom
        render()
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        dictate()
        respond(Activity.RESULT_OK, "检查苏帕贝斯")
        rule.onNodeWithText("检查Supabase").assertIsDisplayed()
        rule.runOnIdle { profile = DictationProfile() }
        rule.onNodeWithText("检查Supabase").assertDoesNotExist()
        field.assertTextEquals("原草稿")
        rule.runOnIdle { profile = custom }
        dictate()
        rule.runOnIdle { profile = DictationProfile() }
        rule.waitForIdle()
        respond(Activity.RESULT_OK, "检查苏帕贝斯")
        field.assertTextEquals("原草稿")
        dictate()
        respond(Activity.RESULT_OK, "检查苏帕贝斯")
        field.assertTextEquals("原草稿\n检查苏帕贝斯")
        assertTrue(sent.isEmpty())
    }

    private fun renderGlossary(active: DictationProfile) {
        profile = active
        rule.setContent {
            CompositionLocalProvider(LocalActivityResultRegistryOwner provides owner) {
                DictationTermSettings(requireNotNull(profile))
            }
        }
        rule.onNodeWithText("听写术语").performClick()
    }

    private fun termField(tag: String) = rule.onNode(hasSetTextAction() and hasAnyAncestor(hasTestTag(tag)))

    @Test @Config(sdk = [34]) fun trySpeakingDoesNotSubmitOrSaveUntilUseAndSaveAreChosen() {
        val active = DictationProfile()
        renderGlossary(active)
        termField("term_spelling").performTextReplacement("Supabase")
        rule.onNodeWithTag("dictation_bilingual").performScrollTo().performClick()
        rule.onNodeWithTag("term_trial").assertIsDisplayed().performClick()
        rule.onNodeWithTag("term_trial").assertIsNotEnabled()
        rule.onNodeWithText("保存").assertIsNotEnabled()
        val intent = requireNotNull(request)
        assertEquals(RecognizerIntent.ACTION_RECOGNIZE_SPEECH, intent.action)
        assertEquals("只说一个名称，试说不会发到对话", intent.getStringExtra(RecognizerIntent.EXTRA_PROMPT))
        assertEquals(speechVocabulary, intent.getStringArrayListExtra(RecognizerIntent.EXTRA_BIASING_STRINGS))
        assertEquals(RecognizerIntent.LANGUAGE_SWITCH_HIGH_PRECISION, intent.getStringExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_SWITCH))
        assertTrue(!intent.extras.toString().contains("Supabase"))
        respond(Activity.RESULT_OK, "苏帕贝斯。", "Supabase")
        rule.onNodeWithText("系统听到「苏帕贝斯。」").assertIsDisplayed()
        termField("term_spelling").assertIsNotFocused()
        termField("term_heard").assertTextEquals("")
        rule.onNodeWithTag("term_use_trial").performClick()
        termField("term_heard").assertTextEquals("苏帕贝斯")
        assertEquals(DictationOptions(), active.options)
        rule.onNodeWithText("保存").performClick()
        rule.runOnIdle {
            assertEquals(DictationOptions(listOf(DictationTerm("Supabase", "苏帕贝斯")), true), active.options)
            assertTrue(edits.isEmpty() && sent.isEmpty())
        }
    }

    @Test fun trialShowsExistingMatchesAndOnlyReplacesManualTextWithConsent() {
        val saved = DictationOptions(listOf(DictationTerm("Supabase", "苏帕贝斯")))
        val active = DictationProfile(saved)
        renderGlossary(active)
        val trial = rule.onNodeWithTag("term_trial")
        trial.performClick()
        respond(Activity.RESULT_OK, "git hub actions")
        rule.onNodeWithText("听写会建议「GitHub Actions」").assertIsDisplayed()
        trial.performClick()
        respond(Activity.RESULT_OK, "苏帕贝斯")
        rule.onNodeWithText("听写会建议「Supabase」").assertIsDisplayed()
        termField("term_spelling").performTextReplacement("Supabase")
        rule.onNodeWithTag("term_use_trial").assertDoesNotExist()
        termField("term_heard").performTextReplacement("苏帕杯斯")
        trial.performClick()
        respond(Activity.RESULT_OK, "苏帕贝思")
        termField("term_heard").assertTextEquals("苏帕杯斯")
        rule.onNodeWithText("替换误听词").performClick()
        termField("term_heard").assertTextEquals("苏帕贝思")
        rule.onNodeWithText("取消").performClick()
        rule.runOnIdle { assertEquals(saved, active.options) }
        rule.onNodeWithText("听写术语").performClick()
        rule.onNodeWithText("系统听到「苏帕贝思」").assertDoesNotExist()
        termField("term_heard").assertTextEquals("")
    }

    @Test fun trialCanRetryAfterMissingServiceNoiseCancelledOrUnsafeInput() {
        val active = DictationProfile()
        renderGlossary(active)
        val trial = rule.onNodeWithTag("term_trial")
        termField("term_spelling").performTextReplacement("Supabase")
        missing = true
        trial.performClick()
        rule.onNodeWithText("用键盘试说").assertIsDisplayed()
        rule.onNodeWithTag("keyboard_dictation_confirm").assertIsNotEnabled()
        rule.onNodeWithTag("keyboard_dictation_cancel").performClick()
        termField("term_spelling").assertTextEquals("Supabase")
        missing = false
        for (value in listOf("咳咳", "取消", "不要发送", "不准部署", "sk-secret-demo", "太长".repeat(50))) {
            trial.performClick()
            respond(Activity.RESULT_OK, value)
            rule.onNodeWithTag("term_use_trial").assertDoesNotExist()
            if (value.startsWith("sk-")) {
                rule.onNodeWithText(value, substring = true).assertDoesNotExist()
                rule.onNodeWithText("这段文字可能含有密钥或个人信息，已忽略").assertIsDisplayed()
            }
            termField("term_heard").assertTextEquals("")
        }
        trial.performClick()
        respond(Activity.RESULT_CANCELED, "苏帕贝斯")
        rule.onNodeWithTag("term_use_trial").assertDoesNotExist()
        trial.performClick()
        respond(Activity.RESULT_OK, "苏帕贝斯")
        rule.onNodeWithTag("term_use_trial").assertIsDisplayed()
        rule.onNodeWithText("取消").performClick()
        assertEquals(DictationOptions(), active.options)
    }

    @Test fun keyboardTrialIgnoresNoiseAndSecretsAndNeedsConfirmationToFillAnAlias() {
        val active = DictationProfile()
        renderGlossary(active)
        missing = true
        termField("term_spelling").performTextReplacement("Supabase")
        val trial = rule.onNodeWithTag("term_trial")
        trial.performClick()
        enterDictation("咳咳")
        rule.onNodeWithText("没有可用文字，请再试一次").assertIsDisplayed()
        enterDictation("太长".repeat(50))
        rule.onNodeWithText("请只说一个名称").assertIsDisplayed()
        enterDictation("sk-secret-demo")
        rule.onNodeWithText("sk-secret-demo", substring = true).assertDoesNotExist()
        rule.onNodeWithText("这段文字可能含有密钥或个人信息，已忽略").assertIsDisplayed()
        rule.onNodeWithTag("term_use_trial").assertDoesNotExist()
        trial.performClick()
        enterDictation("苏帕贝斯。")
        rule.onNodeWithText("输入法原文「苏帕贝斯。」").assertIsDisplayed()
        termField("term_heard").assertTextEquals("")
        rule.onNodeWithTag("term_use_trial").performClick()
        termField("term_heard").assertTextEquals("苏帕贝斯")
        rule.onNodeWithText("取消").performClick()
        assertEquals(DictationOptions(), active.options)
        assertNull(request)
    }

    @Test fun changingProfileDuringTrialCannotImportAnOldRecognition() {
        val active = DictationProfile()
        renderGlossary(active)
        rule.onNodeWithTag("term_trial").performClick()
        val oldCode = requireNotNull(code)
        rule.runOnIdle { profile = DictationProfile() }
        rule.waitForIdle()
        rule.runOnIdle {
            registry.dispatchResult(oldCode, Activity.RESULT_OK, Intent().putStringArrayListExtra(
                RecognizerIntent.EXTRA_RESULTS, arrayListOf("之前的账号"),
            ))
        }
        rule.onNodeWithText("听写术语").performClick()
        rule.onNodeWithText("系统听到「之前的账号」").assertDoesNotExist()
        termField("term_heard").assertTextEquals("")
        assertEquals(DictationOptions(), active.options)
        assertEquals(DictationOptions(), profile!!.options)
    }

    @Test @Config(sdk = [34]) fun saveCustomTermAndBilingualPreferenceThenCancelOrConfirmRemoval() {
        val active = DictationProfile()
        rule.setContent { DictationTermSettings(active) }
        fun enter(tag: String, text: String) {
            rule.onNode(hasSetTextAction() and hasAnyAncestor(hasTestTag(tag))).performTextReplacement(text)
        }
        rule.onNodeWithText("听写术语").performClick()
        enter("term_spelling", "Supabase")
        enter("term_heard", "不要")
        rule.onNodeWithText("保存").performClick()
        rule.onNodeWithText("请只填写听错的词，至少两个字或字母，不含指令").assertExists()
        enter("term_heard", "苏帕贝斯")
        rule.onNodeWithTag("dictation_bilingual").performScrollTo().performClick()
        rule.onNodeWithText("保存").performClick()
        rule.runOnIdle {
            assertEquals(DictationOptions(listOf(DictationTerm("Supabase","苏帕贝斯")), true), active.options)
        }
        rule.onNodeWithText("听写术语").performClick()
        rule.onNodeWithText("移除").performScrollTo().performClick()
        rule.onNodeWithText("取消").performClick()
        rule.runOnIdle { assertEquals(1, active.options.terms.size) }
        rule.onNodeWithText("听写术语").performClick()
        rule.onNodeWithText("移除").performScrollTo().performClick()
        rule.onNodeWithText("保存").performClick()
        rule.runOnIdle {
            assertTrue(active.options.terms.isEmpty())
            assertTrue(active.options.switchLanguages)
        }
    }

    @Test fun otherDraftCannotUseAnEarlierCorrectionOrRecognizerResult() {
        render()
        dictate()
        respond(Activity.RESULT_OK, "旧内容", "另一句")
        rule.onNodeWithText("旧内容").assertIsDisplayed()
        rule.runOnIdle { key = "tomorrow" }
        rule.onNodeWithText("旧内容").assertDoesNotExist()
        dictate()
        rule.runOnIdle { locked = true }
        rule.waitForIdle()
        rule.runOnIdle { locked = false }
        respond(Activity.RESULT_OK, "不能复活")
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("另一个对话")
        assertTrue(edits.isEmpty())
        assertTrue(sent.isEmpty())
    }

    @Test fun planAllowsDictationWithoutMakingAttachmentActionsAvailable() {
        render(plan = true)
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        listOf("相机", "图片", "文件", "创作", "转发对话").forEach { rule.onNodeWithText(it).assertDoesNotExist() }
        rule.onNodeWithText("系统语音输入").performClick()
        respond(Activity.RESULT_OK, "给我一份计划")
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿\n给我一份计划")
        assertEquals(listOf("原草稿\n给我一份计划"), edits)
        assertTrue(sent.isEmpty())
    }

    @Test fun builtinDoesNotExposeUploadsAndIgnoresCancelledOrLateDictation() {
        render(builtin = true)
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("图片").assertDoesNotExist()
        rule.onNodeWithText("系统语音输入").performClick()
        respond(Activity.RESULT_CANCELED, "忽略我")
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿")
        dictate()
        rule.runOnIdle { key = "tomorrow" }
        respond(Activity.RESULT_OK, "不要带过去")
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("另一个对话")
        assertTrue(edits.isEmpty())
        assertTrue(sent.isEmpty())
    }

    @Test fun missingRecognizerKeepsTextAndNormalFileMenuUsable() {
        render()
        missing = true
        dictate()
        rule.onNodeWithText("键盘听写").assertIsDisplayed()
        rule.onNodeWithTag("keyboard_dictation_confirm").assertIsNotEnabled()
        rule.onNodeWithTag("keyboard_dictation_input").performTextReplacement("不要发送")
        rule.onNodeWithTag("keyboard_dictation_cancel").performClick()
        assertTrue(edits.isEmpty())
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿").performTextInput("继续")
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("系统语音输入").assertIsDisplayed()
        rule.onNodeWithText("图片").assertIsDisplayed()
        rule.onNodeWithText("文件").assertIsDisplayed()
        assertTrue(sent.isEmpty())
    }

    @Test fun keyboardSpeechLetsMeChooseAndUndoEnglishSpellingsWithoutSending() {
        render()
        missing = true
        val raw = "让 claude code 用 M C P 查 git hub"
        val standard = "让 Claude Code 用 MCP 查 GitHub"
        val field = rule.onNodeWithTag(V2ComposerTags.INPUT)
        dictate()
        enterDictation(raw)
        rule.onNodeWithText("输入法原文").assertIsDisplayed()
        field.assertTextEquals("原草稿")
        assertTrue(edits.isEmpty())
        rule.onNodeWithText(standard).performClick()
        field.assertTextEquals("原草稿\n$standard")
        rule.onNodeWithTag(V2ComposerTags.ATTACH).performClick()
        rule.onNodeWithText("撤销上次听写").performClick()
        field.assertTextEquals("原草稿")
        dictate()
        enterDictation(raw)
        rule.onNodeWithText("重新说").performClick()
        rule.onNodeWithTag("keyboard_dictation_confirm").assertIsNotEnabled()
        enterDictation(raw)
        rule.onNodeWithText(raw).performClick()
        field.assertTextEquals("原草稿\n$raw")
        assertTrue(sent.isEmpty())
        assertNull(request)
    }

    @Test fun pendingKeyboardDictationCannotFollowADifferentAccountOrConversation() {
        profile = DictationProfile(DictationOptions(listOf(DictationTerm("Supabase", "苏帕贝斯"))))
        render()
        missing = true
        dictate()
        enterDictation("检查苏帕贝斯")
        rule.onNodeWithText("检查Supabase").assertIsDisplayed()
        rule.runOnIdle { profile = DictationProfile() }
        rule.onNodeWithText("检查Supabase").assertDoesNotExist()
        dictate()
        rule.onNodeWithTag("keyboard_dictation_input").performTextReplacement("只给当前对话")
        rule.runOnIdle { key = "tomorrow" }
        rule.onNodeWithTag("keyboard_dictation_input").assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("另一个对话")
        assertTrue(edits.isEmpty())
        assertTrue(sent.isEmpty())
    }

    @Test fun keyboardDictationKeepsOversizeTextEditableAndAppendsPlainTextOnlyOnce() {
        render()
        missing = true
        dictate()
        enterDictation("x".repeat(MAX_IMPORTED_DRAFT))
        rule.onNodeWithText("加入后超过 8000 字，请先缩短文字").assertIsDisplayed()
        assertTrue(edits.isEmpty())
        enterDictation("先读一下日志")
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿\n先读一下日志")
        rule.onNodeWithTag("keyboard_dictation_input").assertDoesNotExist()
        assertEquals(listOf("原草稿\n先读一下日志"), edits)
        assertTrue(sent.isEmpty())
    }

    @Test fun navigatingAwayAndReturningDoesNotResurrectOldAudio() {
        render()
        dictate()
        rule.runOnIdle { key = "tomorrow" }
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("另一个对话")
        rule.runOnIdle { key = "today" }
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿")
        respond(Activity.RESULT_OK, "过期结果")
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("原草稿")
        assertTrue(edits.isEmpty())
        assertTrue(sent.isEmpty())
    }

    @Test fun approvalsNeverApplyToAnotherRequestOrRepeatWhileBusy() {
        val request = V2ApprovalCard("req2", "high_risk_command", "检查本次操作", command = "示例命令")
        var busy by mutableStateOf(false)
        var active by mutableStateOf(request)
        val handled = mutableListOf<String>()
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(conversationId = key, title = "确认操作", device = "本机",
                    agentId = "arch", model = "deepseek-v4.1-flash"),
                messages = listOf(
                    V2Message(V2MessageRole.AGENT, "之前", "08:10", id = "a", kind = "decision",
                        approvalCard = request.copy(id = "req1", status = "stale")),
                    V2Message(V2MessageRole.AGENT, "现在", "08:20", id = "b", kind = "decision",
                        approvalCard = active),
                ),
                extraTop = 0.dp, onBack = {}, onDelete = {}, onOpenAgentPicker = {}, onSend = { sent += it },
                approvalBusy = busy,
                onAllowApproval = { handled += it; busy = true },
                onDenyApproval = { error("unexpected rejection") },
            )
        }
        rule.onNodeWithText("允许执行").performClick()
        rule.onNodeWithText("允许执行").assertIsNotEnabled().performClick()
        rule.onNodeWithText("拒绝").assertIsNotEnabled().performClick()
        rule.runOnIdle { active = request.copy(status = "resolved", chosen = "允许"); busy = false }
        rule.onNodeWithText("允许执行").assertDoesNotExist()
        rule.onNodeWithText("已允许本次执行 · 仅此一次").assertIsDisplayed()
        assertEquals(listOf("req2"), handled)
        assertTrue(sent.isEmpty())
    }

    @Test fun streamingGeneratedButtonsCannotSendBeforeTheReplyIsStable() {
        val markup = "```ui\n" + """{"title":"选择","actions":[{"label":"继续阅读","prompt":"展开下一段"}]}""" + "\n```"
        var writing by mutableStateOf(true)
        val followups = mutableListOf<String>()
        rule.setContent {
            RichMessageBody(markup, streaming = writing, onAction = { followups += it })
        }
        rule.onNodeWithText("继续阅读").assertDoesNotExist()
        rule.runOnIdle { writing = false }
        assertTrue(followups.isEmpty())
        rule.onNodeWithText("继续阅读").performClick()
        assertEquals(listOf("展开下一段"), followups)
    }

    // Legacy text layout assigns a single line even to 380 characters on a 282 dp panel.
    @GraphicsMode(GraphicsMode.Mode.NATIVE)
    @Test fun wrappingChangesVisualHeightButCopyKeepsRawCode() {
        val raw = "const 结果 = '" + "abcdefghijk ".repeat(31) + "';"
        var content by mutableStateOf(raw)
        rule.setContent {
            Box(Modifier.width(282.dp)) {
                RichMessageBody("```" + "really-long-language-name".repeat(6) + "\n" + content + "\n```")
            }
        }
        val body = rule.onNodeWithText(raw, useUnmergedTree = true)
        fun layout(): TextLayoutResult {
            val results = mutableListOf<TextLayoutResult>()
            body.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(results) }
            return results.single { it.layoutInput.text.text == raw }
        }
        assertEquals(false, layout().layoutInput.softWrap)
        val before = body.getBoundsInRoot()
        rule.onNodeWithContentDescription("开启自动换行").performClick()
        val after = body.getBoundsInRoot()
        assertEquals(true, layout().layoutInput.softWrap)
        assertTrue("before=$before after=$after lines=${layout().lineCount}", after.bottom - after.top > before.bottom - before.top)
        rule.runOnIdle { content = raw + "\n  return 结果" }
        rule.onNodeWithContentDescription("关闭自动换行").assertIsDisplayed()
        rule.onNodeWithContentDescription("复制代码").performClick()
        rule.runOnIdle {
            val clipboard = RuntimeEnvironment.getApplication().getSystemService(ClipboardManager::class.java)
            assertEquals(content, clipboard?.primaryClip?.getItemAt(0)?.text?.toString())
        }
        rule.onNodeWithContentDescription("关闭自动换行").performClick()
        rule.onNodeWithContentDescription("开启自动换行").assertIsDisplayed()
    }
}
