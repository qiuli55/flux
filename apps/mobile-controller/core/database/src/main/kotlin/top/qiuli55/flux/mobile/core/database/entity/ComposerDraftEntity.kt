package top.qiuli55.flux.mobile.core.database.entity

import androidx.room.ColumnInfo
import androidx.room.Entity
import androidx.room.PrimaryKey

/** `composer_drafts`：输入框草稿（05 第 3.6 节）。附件在 `attachments`（owner_kind=draft）。 */
@Entity(tableName = "composer_drafts")
data class ComposerDraftEntity(
    /** `new_chat` 或 `task:{taskId}`。 */
    @PrimaryKey
    @ColumnInfo(name = "scope_key")
    val scopeKey: String,
    @ColumnInfo(name = "text")
    val text: String,
    @ColumnInfo(name = "skill_json")
    val skillJson: String?,
    /** null = 自动。 */
    @ColumnInfo(name = "connectors_json")
    val connectorsJson: String?,
    @ColumnInfo(name = "continue_target")
    val continueTarget: String?,
    @ColumnInfo(name = "updated_at")
    val updatedAt: Long,
)
