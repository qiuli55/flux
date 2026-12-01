package top.qiuli55.flux.mobile.core.database.entity

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

/** `conversations`：对话列表与详情缓存（05 第 3.3 节）。 */
@Entity(
    tableName = "conversations",
    indices = [
        Index(value = ["device_id"]),
        Index(value = ["device_id", "origin", "updated_at"]),
    ],
)
data class ConversationEntity(
    @PrimaryKey
    @ColumnInfo(name = "task_id")
    val taskId: String,
    @ColumnInfo(name = "device_id")
    val deviceId: String,
    @ColumnInfo(name = "origin")
    val origin: String,
    @ColumnInfo(name = "title")
    val title: String,
    @ColumnInfo(name = "description")
    val description: String,
    /** 服务端原值。 */
    @ColumnInfo(name = "status")
    val status: String,
    /** 服务端原值；null = 未提供。 */
    @ColumnInfo(name = "liveness")
    val liveness: String?,
    @ColumnInfo(name = "state_version")
    val stateVersion: Long?,
    @ColumnInfo(name = "run_id")
    val runId: String?,
    @ColumnInfo(name = "run_status")
    val runStatus: String?,
    /** epoch 毫秒。 */
    @ColumnInfo(name = "last_progress_at")
    val lastProgressAt: Long?,
    /** `ExecutionSelection` JSON。 */
    @ColumnInfo(name = "execution_json")
    val executionJson: String?,
    @ColumnInfo(name = "pending_execution_json")
    val pendingExecutionJson: String?,
    /** 已打码，≤ 80 字。 */
    @ColumnInfo(name = "last_message_preview")
    val lastMessagePreview: String?,
    @ColumnInfo(name = "created_at")
    val createdAt: Long,
    /** 排序键。 */
    @ColumnInfo(name = "updated_at")
    val updatedAt: Long,
    @ColumnInfo(name = "fetched_at")
    val fetchedAt: Long,
    @ColumnInfo(name = "state_check_failed_at")
    val stateCheckFailedAt: Long?,
    /** 用户删除后、服务端确认前为 true，列表中隐藏。 */
    @ColumnInfo(name = "deleted_locally")
    val deletedLocally: Boolean = false,
)
