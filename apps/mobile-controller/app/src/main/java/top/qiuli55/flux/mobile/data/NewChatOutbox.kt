package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.CancellationException
import kotlinx.serialization.Serializable

@Serializable
data class NewChatMessage(
    val requestId: String,
    val content: String,
    val attachments: List<UploadedAttachment>,
    val directImages: Boolean,
    val preferencesRevision: Int? = null,
) {
    val attachmentIds get() = attachments.map { it.id }
}

@Serializable
data class NewChatOutbox(
    val first: NewChatMessage,
    val agentId: String,
    val model: String,
    val keyId: String?,
    val permissionMode: String,
    val decisionMode: String,
    val sourceRef: String?,
    val taskId: String? = null,
    val started: Boolean = false,
    val followups: List<NewChatMessage> = emptyList(),
)

/**
 * Persist each acknowledgement before moving to the next request. Re-read the active
 * outbox after every suspended call, since the user can send more in the meantime.
 */
internal suspend fun flushNewChat(
    read: () -> NewChatOutbox,
    save: (NewChatOutbox) -> Unit,
    create: suspend (NewChatOutbox) -> String,
    start: suspend (String) -> Unit,
    preferenceRevision: suspend () -> Int,
    submit: suspend (String, NewChatMessage, Int) -> Unit,
): String {
    val initial = read()
    val taskId = initial.taskId ?: create(initial).also { id ->
        save(read().copy(taskId = id))
    }
    if (!read().started) {
        start(taskId)
        save(read().copy(started = true))
    }
    while (true) {
        val next = read().followups.firstOrNull() ?: return taskId
        val revision = next.preferencesRevision ?: preferenceRevision().also { value ->
            val current = read()
            save(current.copy(followups = listOf(next.copy(preferencesRevision = value)) + current.followups.drop(1)))
        }
        try {
            // Messages sent before the first acknowledgement have no observed Run.
            submit(taskId, next, revision)
        } catch (error: FluxApiException) {
            if (error.code == "chat_preferences_changed") {
                val current = read()
                save(current.copy(followups = listOf(next.copy(preferencesRevision = null)) + current.followups.drop(1)))
            }
            throw error
        }
        val current = read()
        if (current.followups.firstOrNull()?.requestId != next.requestId) {
            throw CancellationException("New-chat draft changed")
        }
        save(current.copy(followups = current.followups.drop(1)))
    }
}
