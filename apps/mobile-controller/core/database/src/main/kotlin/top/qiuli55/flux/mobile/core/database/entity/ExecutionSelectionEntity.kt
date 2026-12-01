package top.qiuli55.flux.mobile.core.database.entity

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.PrimaryKey

/** `execution_selections`：每个对话的执行设置与默认值（05 第 3.8 节）。 */
@Entity(tableName = "execution_selections")
data class ExecutionSelectionEntity(
    /**
     * `task:{taskId}`；`default:chat`（新普通单聊默认）；`default:assistant`（助理空间默认）；
     * `agent:{AGENT_KEY}`（该 Agent 上次使用的来源与模型）。
     */
    @PrimaryKey
    @ColumnInfo(name = "scope_key")
    val scopeKey: String,
    @ColumnInfo(name = "agent")
    val agent: String,
    @ColumnInfo(name = "source_id")
    val sourceId: String?,
    @ColumnInfo(name = "model_id")
    val modelId: String?,
    @ColumnInfo(name = "thinking")
    val thinking: String?,
    /** 过渡做法中「本轮结束后提交」（03 第 7.3 节「待提交」）。 */
    @ColumnInfo(name = "pending_submit")
    val pendingSubmit: Boolean,
    @ColumnInfo(name = "updated_at")
    val updatedAt: Long,
)
