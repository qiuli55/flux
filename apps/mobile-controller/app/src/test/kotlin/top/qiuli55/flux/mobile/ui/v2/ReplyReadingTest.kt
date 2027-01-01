package top.qiuli55.flux.mobile.ui.v2

import android.speech.tts.TextToSpeech
import android.speech.tts.Voice
import androidx.activity.ComponentActivity
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTextInputSelection
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.lifecycle.Lifecycle
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

private class RecordingSpeaker : ReplySpeaker {
    var text = ""
    lateinit var end: (String?) -> Unit
    var closes = 0
    override fun start(text: String, finish: (String?) -> Unit) {
        this.text = text
        end = finish
    }

    override fun close() {
        closes++
    }
}

class ReadingRulesTest {
    @Test fun longRepliesAreCompleteAndNeverSplitPairedCharacters() {
        val text = ("开头。🔍\n" + "长代码".repeat(230) + "  ").repeat(8)
        for (limit in listOf(2, 3, 9, 41, 420)) {
            val parts = readingChunks(text, limit)
            assertEquals(text, parts.joinToString(""))
            assertTrue(parts.all { it.length in 1..limit && !it.last().isHighSurrogate() && !it.first().isLowSurrogate() })
        }
        assertEquals("第一句。", readingChunks("第一句。然后下一句", 6).first())
    }

    @Test fun staleOrDuplicateCallbacksCannotEndANewerPlayback() {
        val speakers = mutableListOf<RecordingSpeaker>()
        val reader = ReplyReading { RecordingSpeaker().also(speakers::add) }
        reader.play(" ")
        assertTrue(speakers.isEmpty())
        reader.play("甲")
        reader.play("忽略")
        reader.stop()
        reader.stop()
        reader.play("乙")
        speakers.first().end("过期错误")
        assertNull(reader.error)
        assertTrue(reader.playing)
        speakers.last().end("缺少语音")
        speakers.last().end(null)
        assertEquals("缺少语音", reader.error)
        assertFalse(reader.playing)
        assertEquals(listOf(1, 1), speakers.map { it.closes })
        assertEquals(listOf("甲", "乙"), speakers.map { it.text })
    }

    @Test fun missingEngineCannotCrashOrLeaveAStuckStopButton() {
        val reader = ReplyReading { throw IllegalStateException() }
        reader.play("一段话")
        assertFalse(reader.playing)
        assertTrue(reader.error!!.contains("语音"))
    }
}

@OptIn(androidx.compose.ui.test.ExperimentalTestApi::class)
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w320dp-h600dp-mdpi")
class ReplyReadingTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()
    private val speakers = mutableListOf<RecordingSpeaker>()
    private var scope by mutableStateOf("one")
    private var answer by mutableStateOf("开头。只读这段。结尾。")

    private fun render() {
        rule.setContent {
            CompositionLocalProvider(LocalReplySpeaker provides { RecordingSpeaker().also(speakers::add) }) {
                V2ChatScreen(
                    chat = V2ChatState("task", "朗读测试", "本机", "entry", "model"),
                    messages = listOf(V2Message(V2MessageRole.AGENT, answer, "10:01", id = "saved")),
                    extraTop = 0.dp, showHandoff = false, onBack = {}, onDelete = {},
                    onOpenAgentPicker = {}, onSend = { error("unintended send") },
                    onStopTask = { error("reading must not stop the task") },
                    onStopRun = { error("reading must not stop the run") },
                    draftScopeKey = scope, initialDraft = "保留草稿",
                )
            }
        }
        rule.onNodeWithContentDescription("回复操作").performClick()
    }

    @Test fun aNetworkOrUninstalledVoiceIsNeverTheFallback() {
        fun voice(name: String, locale: Locale, network: Boolean = false, features: Set<String> = emptySet()) =
            Voice(name, locale, Voice.QUALITY_HIGH, Voice.LATENCY_NORMAL, network, features)
        val cn = voice("local", Locale.CHINA)
        val us = voice("english", Locale.US)
        val missing = setOf(
            voice("online", Locale.CHINA, network = true),
            voice("missing", Locale.CHINA, features = setOf(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)),
            us,
        )
        assertNull(replyVoice(missing, "这是中文", Locale.US))
        assertEquals(cn, replyVoice(missing + cn, "这是中文", Locale.US))
        assertEquals(us, replyVoice(missing + cn, "Flux", Locale.CHINA))
    }

    @Test fun listenWithoutLosingTheComposerThenStopSpeechOrChangeWorkspace() {
        render()
        assertTrue(speakers.isEmpty())
        rule.onNodeWithText("朗读").performClick()
        rule.onNodeWithTag("reply_selection").assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertIsDisplayed().performTextInput("继续")
        rule.onNodeWithText("停止朗读").assertIsDisplayed().performClick()
        assertEquals(answer, speakers.single().text)
        assertEquals(1, speakers.single().closes)
        rule.onNodeWithText("停止朗读").assertDoesNotExist()
        rule.onNodeWithContentDescription("回复操作").performClick()
        rule.onNodeWithText("朗读").performClick()
        rule.onNodeWithText("停止朗读").assertIsDisplayed()
        rule.runOnIdle { scope = "two" }
        rule.onNodeWithText("停止朗读").assertDoesNotExist()
        assertEquals(listOf(1, 1), speakers.map { it.closes })
    }

    @Test fun changedFullReplyStopsPlaybackWithoutReplacingTheDraft() {
        render()
        rule.onNodeWithText("朗读").performClick()
        rule.onNodeWithText("停止朗读").assertIsDisplayed()
        rule.runOnIdle { answer = "同步之后的正文" }
        rule.onNodeWithText("停止朗读").assertDoesNotExist()
        assertEquals(1, speakers.single().closes)
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("保留草稿")
    }

    @Test fun selectedAndFullPlaybackNeverOverlap() {
        render()
        rule.onNodeWithText("朗读").performClick()
        rule.onNodeWithContentDescription("回复操作").performClick()
        rule.onNodeWithText("选取文字").performClick()
        assertEquals(1, speakers.single().closes)
        rule.onNodeWithText("朗读全文").performClick()
        rule.onNodeWithText("正在朗读全文").assertIsDisplayed()
        assertEquals(listOf(1, 0), speakers.map { it.closes })
        rule.onNodeWithText("停止朗读").performClick()
        assertEquals(listOf(1, 1), speakers.map { it.closes })
    }

    @Test fun pickingTextIsSilentAndPreviewStopsOnlyTheSelectedReading() {
        render()
        rule.onNodeWithText("选取文字").performClick()
        rule.onNodeWithTag("reply_selection").performTextInputSelection(TextRange(3, 7))
        assertTrue(speakers.isEmpty())
        rule.onNodeWithText("朗读选段").performClick()
        rule.onNodeWithText("分享选段").performClick()
        rule.onNodeWithTag("reply_share_preview").assertTextEquals("只读这段")
        assertEquals("只读这段", speakers.single().text)
        assertEquals(1, speakers.single().closes)
        rule.onNodeWithText("返回修改").performClick()
        rule.onNodeWithText("朗读选段").performClick()
        rule.runOnIdle { answer = "更新后的内容" }
        rule.onNodeWithTag("reply_selection").assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("保留草稿")
        assertEquals(listOf(1, 1), speakers.map { it.closes })
    }

    @Test fun leavingForegroundStopsAudioAndDoesNotAutoplayOnResume() {
        render()
        rule.onNodeWithText("朗读").performClick()
        rule.onNodeWithText("停止朗读").assertIsDisplayed()
        rule.activityRule.scenario.moveToState(Lifecycle.State.STARTED)
        rule.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        rule.onNodeWithText("停止朗读").assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertIsDisplayed()
        assertEquals(1, speakers.single().closes)
    }
}
