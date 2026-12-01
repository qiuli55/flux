package top.qiuli55.flux.mobile.core.database.entity

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

/**
 * `queued_tasks`：账号服务排队任务的本地镜像缓存（docs/ENGINEERING.md 5.2.7）。
 *
 * 只作缓存，权威状态在账号服务；字段对应领域模型 `QueuedTask`。
 */
@Entity(
    tableName = "queued_tasks",
    indices = [Index(value = ["state"]), Index(value = ["task_id"])],
)
data class QueuedTaskEntity(
    @PrimaryKey
    @ColumnInfo(name = "queue_id")
    val queueId: String,
    /** `send_message` / `new_thread` / `assistant_message` / `organize` / `extract_to_creation` 或原值。 */
    @ColumnInfo(name = "kind")
    val kind: String,
    /** `queued` / `dispatched` / `running` / `done` / `failed` / `cancelled` 或原值。 */
    @ColumnInfo(name = "state")
    val state: String,
    /** 电脑取走后对应的对话 ID。 */
    @ColumnInfo(name = "task_id")
    val taskId: String?,
    @ColumnInfo(name = "title")
    val title: String,
    @ColumnInfo(name = "client_message_id")
    val clientMessageId: String?,
    @ColumnInfo(name = "created_at")
    val createdAt: Long,
    @ColumnInfo(name = "updated_at")
    val updatedAt: Long,
)
