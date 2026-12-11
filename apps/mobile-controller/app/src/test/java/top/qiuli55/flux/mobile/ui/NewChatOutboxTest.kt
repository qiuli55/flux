package top.qiuli55.flux.mobile.ui

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.DraftScope
import top.qiuli55.flux.mobile.data.DraftStore
import top.qiuli55.flux.mobile.data.InMemoryDraftBackend
import top.qiuli55.flux.mobile.data.NewChatMessage
import top.qiuli55.flux.mobile.data.NewChatOutbox
import top.qiuli55.flux.mobile.data.UploadedAttachment
import top.qiuli55.flux.mobile.data.flushNewChat

class NewChatOutboxTest {
    @Test
    fun rapidFollowupsWaitForTheSameTaskAndStayInSendOrder() = runBlocking {
        val backend = InMemoryDraftBackend()
        val store = DraftStore(backend)
        val scope = DraftScope("fixture", "node", DraftScope.NEW_CHAT_TASK)
        val first = NewChatMessage(
            "first-id", "first", listOf(UploadedAttachment(id = "picture", mime = "image/png")), true,
        )
        val createEntered = CompletableDeferred<Unit>()
        val createReply = CompletableDeferred<String>()
        val sequence = mutableListOf<String>()
        store.saveNewChat(scope, NewChatOutbox(first, "codex", "model", "key", "plan", "auto", null))
        val submission = launch {
            val result = flushNewChat(
                read = { store.load(scope).newChatOutbox!! },
                save = { store.saveNewChat(scope, it) },
                create = {
                    assertTrue(it.first.directImages)
                    assertEquals(listOf("picture"), it.first.attachmentIds)
                    createEntered.complete(Unit)
                    createReply.await()
                },
                start = { sequence.add("start:$it") },
                preferenceRevision = { 7 },
                submit = { task, message, revision ->
                    assertEquals("task", task)
                    assertEquals(7, revision)
                    sequence.add(message.requestId)
                },
            )
            assertEquals("task", result)
        }
        createEntered.await()
        val restored = DraftStore(backend)
        val draft = restored.load(scope).newChatOutbox!!
        restored.saveNewChat(scope, draft.copy(followups = listOf(
            NewChatMessage("second-id", "second", emptyList(), false),
            NewChatMessage("third-id", "third", emptyList(), false),
        )))
        assertEquals(emptyList<String>(), sequence)
        createReply.complete("task")
        submission.join()
        assertEquals(listOf("start:task", "second-id", "third-id"), sequence)
        assertTrue(restored.load(scope).newChatOutbox!!.followups.isEmpty())
    }
}
