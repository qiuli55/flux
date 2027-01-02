package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.DraftScope
import top.qiuli55.flux.mobile.data.DraftStore
import top.qiuli55.flux.mobile.data.InMemoryDraftBackend
import top.qiuli55.flux.mobile.data.UploadedAttachment

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2DraftRestoreTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun mountingComposerDoesNotPublishAnEmptyEditBeforeStoredDraftArrives() {
        val scope = DraftScope("owner", "device", "task")
        val store = DraftStore(InMemoryDraftBackend())
        store.updateDraft(scope, "保留待发消息", emptyList())
        val edits = mutableListOf<String>()
        rule.setContent {
            var draft by remember { mutableStateOf("") }
            LaunchedEffect(scope) { draft = store.load(scope).text }
            V2ChatScreen(
                chat = V2ChatState(null, "任务", "设备", "codex", "native"),
                messages = emptyList(), extraTop = 0.dp, onBack = {}, onDelete = {},
                onOpenAgentPicker = {}, onSend = { error("restoring must never submit") },
                draftScopeKey = scope.storageKey(), initialDraft = draft,
                onDraftChange = {
                    edits.add(it)
                    draft = it
                    store.updateDraft(scope, it, emptyList())
                },
            )
        }
        val input = rule.onNodeWithTag(V2ComposerTags.INPUT)
        input.assertTextEquals("保留待发消息")
        rule.runOnIdle {
            assertEquals(emptyList<String>(), edits)
            assertEquals("保留待发消息", store.load(scope).text)
        }
        input.performTextReplacement("更改后")
        rule.runOnIdle { assertEquals("更改后", store.load(scope).text) }
        input.performTextClearance()
        rule.runOnIdle {
            assertEquals("", store.load(scope).text)
            assertEquals(listOf("更改后", ""), edits)
        }
    }

    @Test
    fun discardingARestoredDraftRequiresConfirmationAndAlsoRemovesAttachmentReferences() {
        var text = "待发"
        val files = mutableListOf(UploadedAttachment("file-a"), UploadedAttachment("file-b"))
        var exits = 0
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(null, "新对话", "设备", "codex", "native"),
                messages = emptyList(), extraTop = 0.dp, onBack = { exits++ }, onDelete = {},
                onOpenAgentPicker = {}, onSend = { error("unexpected send") },
                initialDraft = text, onDraftChange = { text = it }, attachments = files,
                onRemoveAttachment = { id -> files.removeAll { it.id == id } },
            )
        }
        val back = rule.onNodeWithContentDescription("关闭")
        back.performClick()
        rule.onNodeWithTag(FluxConfirmTags.DISMISS).performClick()
        rule.runOnIdle {
            assertEquals(0, exits)
            assertEquals("待发", text)
            assertEquals(2, files.size)
        }
        back.performClick()
        rule.onNodeWithTag(FluxConfirmTags.CONFIRM).performClick()
        rule.runOnIdle {
            assertEquals(1, exits)
            assertEquals("", text)
            assertEquals(0, files.size)
        }
    }
}
