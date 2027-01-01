package top.qiuli55.flux.mobile.ui.v2

import android.app.Application
import android.content.ActivityNotFoundException
import android.content.ClipboardManager
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInputSelection
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

private val reply = V2Message(V2MessageRole.AGENT, "开头。只发这段。结尾。", "10:00", id = "answer")

class ReplyProjectionTest {
    @Test fun selectionDoesNotDefaultToEverythingOrSplitAnEmoji() {
        val text = "选🔍中"
        assertNull(TextFieldValue(text).selectedExcerpt())
        assertNull(TextFieldValue(text, TextRange(1, 2)).selectedExcerpt())
        assertNull(TextFieldValue(text, TextRange(2, 3)).selectedExcerpt())
        assertEquals("🔍", TextFieldValue(text, TextRange(3, 1)).selectedExcerpt())
        assertNull(TextFieldValue("   ", TextRange(0, 3)).selectedExcerpt())
    }

    @Test fun hiddenFieldsAndMalformedCardInstructionsNeverEnterTheExcerpt() {
        val body = "提示\n\n```ui\n" +
            """{"title":"检查","body":"可见内容","items":[{"label":"已核对","done":true}],"metrics":[{"label":"数值","value":"42"}],"actions":[{"label":"提交","prompt":"hidden_a"}],"private":"hidden_b"}""" +
            "\n```\n\n```a2ui\nhidden_c\n```\n\n```kt\nval n = 1\n```"
        val plain = requireNotNull(reply.copy(text = body).excerptBody())
        assertTrue("可见内容" in plain && "val n = 1" in plain)
        assertTrue("已核对" in plain && "数值 42" in plain)
        assertEquals(plain, reply.copy(text = body).menuText())
        assertFalse("hidden" in plain)
        assertFalse("prompt" in plain)
        assertFalse("提交" in plain)
    }

    @Test fun ordinaryMarkdownKeepsItsCodeFencesForFullCopyAndQuote() {
        val code = "**说明**\n\n```kt\nval x = 1\n```"
        assertEquals(code, reply.copy(text = code).menuText())
        assertNull(reply.copy(text = "```ag-ui\n{bad data}\n```").menuText())
    }

    @Test fun attachmentsToolsAndUnsavedRepliesStayOutOfExport() {
        assertEquals(reply.text, reply.copy(kind = "run_finished").excerptBody())
        for (kind in listOf("artifact_card", "decision", "decision_result", "secure_input", "attachments", "handoff", "tool")) {
            assertNull(reply.copy(kind = kind).excerptBody())
        }
        assertNull(reply.copy(id = "").excerptBody())
        assertNull(reply.copy(role = V2MessageRole.SYSTEM).excerptBody())
        assertNull(reply.copy(text = "文".repeat(65537)).excerptBody())
    }
}

@OptIn(androidx.compose.ui.test.ExperimentalTestApi::class)
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w360dp-h760dp-mdpi")
class ReplyExcerptTest {
    @get:Rule val rule = createComposeRule()
    private val app: Application get() = RuntimeEnvironment.getApplication()
    private var scope by mutableStateOf("a")
    private var current by mutableStateOf(reply)

    private fun open() {
        rule.setContent {
            Box(Modifier.fillMaxSize()) {
                V2ChatScreen(
                    chat = V2ChatState("task", "选取测试", "本机", "entry", "model"),
                    messages = listOf(current), extraTop = 0.dp, showHandoff = false,
                    onBack = {}, onDelete = {}, onOpenAgentPicker = {}, onSend = { error("unintended send") },
                    draftScopeKey = scope, initialDraft = "我的草稿",
                )
            }
        }
        rule.onNodeWithContentDescription("回复操作").performClick()
        rule.onNodeWithText("重发").assertDoesNotExist()
        rule.onNodeWithText("选取文字").performClick()
        rule.onNodeWithText("分享选段").assertIsNotEnabled()
        rule.onNodeWithText("复制选段").assertIsNotEnabled()
        rule.onNodeWithTag("reply_selection").performTextInputSelection(TextRange(3, 7))
    }

    @Test fun partialCopyKeepsTheDraftAndLeavesTheChooserClosed() {
        open()
        rule.onNodeWithText("复制选段").assertIsEnabled().performClick()
        rule.onNodeWithTag("reply_selection").assertDoesNotExist()
        val clipboard = app.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        assertEquals("只发这段", clipboard.primaryClip?.getItemAt(0)?.text.toString())
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextEquals("我的草稿")
    }

    @Test fun previewIsExactAndInvalidatedByChangeOfWorkspaceOrMessage() {
        open()
        rule.onNodeWithText("分享选段").performClick()
        rule.onNodeWithTag("reply_share_preview").assertTextEquals("只发这段")
        rule.onNodeWithText("返回修改").performClick()
        rule.onNodeWithText("全选").performClick()
        rule.onNodeWithText("分享选段").performClick()
        rule.onNodeWithTag("reply_share_preview").assertTextEquals(reply.text)
        rule.runOnIdle { current = reply.copy(text = "已撤回") }
        rule.onNodeWithText("选择应用").assertDoesNotExist()
        rule.onNodeWithContentDescription("回复操作").performClick()
        rule.onNodeWithText("选取文字").performClick()
        rule.onNodeWithText("全选").performClick()
        rule.onNodeWithText("分享选段").performClick()
        rule.runOnIdle { scope = "another" }
        rule.onNodeWithText("选择应用").assertDoesNotExist()
        rule.onNodeWithTag("reply_selection").assertDoesNotExist()
    }

    @Test fun aFailedChooserLeavesTheSelectionAvailableForCopy() {
        val external = mutableListOf<String>()
        rule.setContent {
            ReplyExcerptSheet(
                body = reply.text, onDismiss = { error("must retain selection") }, onCopy = {},
                onShare = { external += it; false },
            )
        }
        rule.onNodeWithTag("reply_selection").performTextInputSelection(TextRange(3, 7))
        rule.onNodeWithText("分享选段").performClick()
        rule.onNodeWithTag("reply_share_preview").assertTextEquals("只发这段")
        assertTrue(external.isEmpty())
        rule.onNodeWithText("选择应用").performClick()
        rule.onNodeWithText("暂时无法打开分享面板", substring = true).assertIsDisplayed()
        assertEquals(listOf("只发这段"), external)
        rule.onNodeWithText("返回修改").performClick()
        rule.onNodeWithText("复制选段").assertIsEnabled()
    }

    @Test fun oversizedSelectionCanBeCopiedButNeverSharedOrSilentlyTruncated() {
        rule.setContent {
            ReplyExcerptSheet(
                body = "文".repeat(MAX_IMPORTED_DRAFT + 1), onDismiss = {}, onCopy = {},
                onShare = { error("too long") },
            )
        }
        rule.onNodeWithText("全选").performClick()
        rule.onNodeWithText("复制选段").assertIsEnabled()
        rule.onNodeWithText("分享选段").assertIsNotEnabled()
        rule.onNodeWithText("选段过长", substring = true).assertIsDisplayed()
    }

    @Suppress("DEPRECATION")
    @Test fun systemChooserCarriesOnlyReviewedTextWithoutIdentifiersUrisOrGrants() {
        val intents = mutableListOf<Intent>()
        val context = object : ContextWrapper(app) {
            override fun startActivity(intent: Intent) {
                intents.add(intent)
                throw ActivityNotFoundException()
            }
        }
        assertFalse(launchReplyShare(context, "  "))
        assertFalse(launchReplyShare(context, "字".repeat(MAX_IMPORTED_DRAFT + 1)))
        assertTrue(intents.isEmpty())
        assertFalse(launchReplyShare(context, "只发这段"))
        val chooser = intents.single()
        assertEquals(Intent.ACTION_CHOOSER, chooser.action)
        val payload = checkNotNull(chooser.getParcelableExtra<Intent>(Intent.EXTRA_INTENT))
        assertEquals(Intent.ACTION_SEND, payload.action)
        assertEquals("text/plain", payload.type)
        assertEquals("只发这段", payload.getStringExtra(Intent.EXTRA_TEXT))
        assertEquals(setOf(Intent.EXTRA_TEXT), payload.extras?.keySet())
        assertEquals(0, payload.flags)
        assertNull(payload.component)
        assertNull(payload.clipData)
        assertNull(payload.data)
    }
}
