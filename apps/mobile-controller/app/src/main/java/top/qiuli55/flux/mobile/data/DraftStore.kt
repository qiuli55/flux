package top.qiuli55.flux.mobile.data

import android.content.Context
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import java.util.UUID

/**
 * 草稿与待确认操作的作用域：按「账号 × 执行节点 × 任务」隔离，
 * 切换账号或设备时绝不会把上一作用域的草稿、附件或幂等键带过去。
 */
data class DraftScope(
    val accountKey: String,
    val nodeKey: String,
    val taskKey: String,
) {
    fun storageKey(): String {
        val acc = accountKey.trim().ifBlank { "local" }
        val node = nodeKey.trim().ifBlank { "default" }
        val task = taskKey.trim().ifBlank { NEW_CHAT_TASK }
        return "v1|$acc|$node|$task"
    }

    companion object {
        const val NEW_CHAT_TASK = "__new_chat__"
        const val NEW_ASSISTANT_TASK = "__new_assistant__"
    }
}

@Serializable
data class PendingTurnRequest(
    val id: String,
    val content: String,
    val attachmentIds: List<String>,
    val observedRunId: String?,
    val preferences: ChatSendPreferences,
    val directImages: Boolean,
)

@Serializable
data class ScopedDraft(
    val text: String = "",
    val attachments: List<UploadedAttachment> = emptyList(),
    val pendingRequestId: String? = null,
    val pendingText: String? = null,
    val pendingAttachmentIds: List<String> = emptyList(),
    val pendingTurn: PendingTurnRequest? = null,
    val newChatOutbox: NewChatOutbox? = null,
) {
    val isEmpty: Boolean
        get() = text.isBlank() && attachments.isEmpty() && pendingRequestId.isNullOrBlank() && pendingTurn == null && newChatOutbox == null
}

interface DraftStorageBackend {
    fun getString(key: String): String?
    fun putString(key: String, value: String)
    fun remove(key: String)
}

class SharedPrefsDraftBackend(context: Context) : DraftStorageBackend {
    private val prefs by lazy {
        context.applicationContext.getSharedPreferences("flux_scoped_drafts", Context.MODE_PRIVATE)
    }

    override fun getString(key: String): String? = prefs.getString(key, null)

    override fun putString(key: String, value: String) {
        prefs.edit().putString(key, value).apply()
    }

    override fun remove(key: String) {
        prefs.edit().remove(key).apply()
    }
}

class InMemoryDraftBackend : DraftStorageBackend {
    private val map = linkedMapOf<String, String>()
    override fun getString(key: String): String? = map[key]
    override fun putString(key: String, value: String) { map[key] = value }
    override fun remove(key: String) { map.remove(key) }
}

/**
 * 持久化草稿、待发附件引用与首条消息幂等操作 ID（进程被回收后可恢复）。
 */
class DraftStore(
    private val backend: DraftStorageBackend,
    private val idGenerator: () -> String = { UUID.randomUUID().toString() },
) {
    constructor(context: Context) : this(SharedPrefsDraftBackend(context))

    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = false
    }

    fun load(scope: DraftScope): ScopedDraft {
        val raw = backend.getString(scope.storageKey()) ?: return ScopedDraft()
        return runCatching { json.decodeFromString<ScopedDraft>(raw) }.getOrDefault(ScopedDraft())
    }

    fun save(scope: DraftScope, draft: ScopedDraft) {
        if (draft.isEmpty) {
            backend.remove(scope.storageKey())
            return
        }
        backend.putString(scope.storageKey(), json.encodeToString(draft))
    }

    fun updateDraft(
        scope: DraftScope,
        text: String,
        attachments: List<UploadedAttachment>,
    ): ScopedDraft {
        val prev = load(scope)
        val cleanText = text.trim()
        val attIds = attachments.map { it.id }
        val keepPending = !prev.pendingRequestId.isNullOrBlank() &&
            prev.pendingText == cleanText &&
            prev.pendingAttachmentIds == attIds
        val next = ScopedDraft(
            text = text,
            attachments = attachments,
            pendingRequestId = if (keepPending) prev.pendingRequestId else null,
            pendingText = if (keepPending) prev.pendingText else null,
            pendingAttachmentIds = if (keepPending) prev.pendingAttachmentIds else emptyList(),
            pendingTurn = prev.pendingTurn,
            newChatOutbox = prev.newChatOutbox,
        )
        save(scope, next)
        return next
    }

    /**
     * 发送前获取或生成幂等操作 ID：
     * - 与上次未确认发送的文本 + 附件完全一致时沿用原 ID（超时重试不会重复建任务）；
     * - 发送成功清掉后，用户主动再发相同文字会生成全新 ID。
     */
    fun preparePendingRequestId(
        scope: DraftScope,
        text: String,
        attachments: List<UploadedAttachment>,
    ): String {
        val cleanText = text.trim()
        val attIds = attachments.map { it.id }
        val prev = load(scope)
        val existing = prev.pendingRequestId?.takeIf {
            it.isNotBlank() && prev.pendingText == cleanText && prev.pendingAttachmentIds == attIds
        }
        if (existing != null) return existing
        val created = idGenerator()
        save(
            scope,
            ScopedDraft(
                text = text,
                attachments = attachments,
                pendingRequestId = created,
                pendingText = cleanText,
                pendingAttachmentIds = attIds,
            ),
        )
        return created
    }

    fun savePendingTurn(scope: DraftScope, request: PendingTurnRequest?) {
        save(scope, load(scope).copy(pendingTurn = request))
    }

    fun saveNewChat(scope: DraftScope, outbox: NewChatOutbox?) {
        save(scope, load(scope).copy(newChatOutbox = outbox))
    }

    fun clear(scope: DraftScope) {
        backend.remove(scope.storageKey())
    }
}
