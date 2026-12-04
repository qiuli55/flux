package top.qiuli55.flux.mobile.core.database.entity

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

/**
 * `messages`：消息缓存与本地未发出消息（05 第 3.4 节）。
 *
 * 排序：`ORDER BY CASE WHEN seq IS NULL THEN 1 ELSE 0 END, seq, created_at`，
 * 即本地未发出消息排在服务端消息之后。
 */
@Entity(
    tableName = "messages",
    indices = [
        Index(value = ["server_id"], unique = true),
        Index(value = ["task_id", "seq"]),
        Index(value = ["client_message_id"], unique = true),
        Index(value = ["draft_scope"]),
    ],
)
data class MessageEntity(
    @PrimaryKey
    @ColumnInfo(name = "local_id")
    val localId: String,
    /** 服务端消息 id；唯一约束防止重复写入。 */
    @ColumnInfo(name = "server_id")
    val serverId: String?,
    /** 新对话首条消息在创建前为 null，创建成功后回填。 */
    @ColumnInfo(name = "task_id")
    val taskId: String?,
    /** 新对话首条消息的临时归属（`new_chat`）。 */
    @ColumnInfo(name = "draft_scope")
    val draftScope: String?,
    @ColumnInfo(name = "seq")
    val seq: Int?,
    @ColumnInfo(name = "role")
    val role: String,
    @ColumnInfo(name = "kind")
    val kind: String,
    /** 已打码正文。 */
    @ColumnInfo(name = "content")
    val content: String,
    /** 已去除 `path` 等字段的 JSON。 */
    @ColumnInfo(name = "payload_json")
    val payloadJson: String?,
    @ColumnInfo(name = "created_at")
    val createdAt: Long,
    /** 仅本地用户消息。 */
    @ColumnInfo(name = "send_state")
    val sendState: String?,
    @ColumnInfo(name = "client_message_id")
    val clientMessageId: String?,
    /** 关联 `pending_operations`。 */
    @ColumnInfo(name = "operation_id")
    val operationId: String?,
    @ColumnInfo(name = "execution_snapshot_json")
    val executionSnapshotJson: String?,
    /** `kind=attachments` 的消息合并到哪条用户消息的 `local_id`。 */
    @ColumnInfo(name = "merged_into")
    val mergedInto: String?,
)
