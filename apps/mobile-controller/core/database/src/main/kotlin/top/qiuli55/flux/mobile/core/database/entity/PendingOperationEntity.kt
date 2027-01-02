package top.qiuli55.flux.mobile.core.database.entity

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey

/** `pending_operations`：本地写操作记录（05 第 3.7、9 节）。 */
@Entity(
    tableName = "pending_operations",
    indices = [
        Index(value = ["target_key"]),
        Index(value = ["state"]),
        Index(value = ["created_at"]),
    ],
)
data class PendingOperationEntity(
    /** 本地 UUID；有服务端幂等支持时作为 `client_operation_id` 提交。 */
    @PrimaryKey
    @ColumnInfo(name = "operation_id")
    val operationId: String,
    /**
     * `create_task` / `send_message` / `continue` / `resume` / `fork` / `organize` /
     * `extract` / `cancel_run` / `delete_task` / `rename_task` / `save_artifact` / `save_design`。
     */
    @ColumnInfo(name = "kind")
    val kind: String,
    /** 对象标识（`task:{id}`、`artifact:{id}` 等）。 */
    @ColumnInfo(name = "target_key")
    val targetKey: String?,
    /** `queued` / `in_flight` / `succeeded` / `failed` / `unknown` / `blocked` / `cancelled`。 */
    @ColumnInfo(name = "state")
    val state: String,
    /** 重放所需的请求体（不含令牌与密钥明文）。 */
    @ColumnInfo(name = "request_json")
    val requestJson: String,
    @ColumnInfo(name = "result_json")
    val resultJson: String?,
    @ColumnInfo(name = "error_code")
    val errorCode: String?,
    @ColumnInfo(name = "error_message")
    val errorMessage: String?,
    @ColumnInfo(name = "attempts")
    val attempts: Int,
    @ColumnInfo(name = "created_at")
    val createdAt: Long,
    @ColumnInfo(name = "updated_at")
    val updatedAt: Long,
    /** 前一个操作的 `operation_id`（同一对话顺序发送）。 */
    @ColumnInfo(name = "depends_on")
    val dependsOn: String?,
)
