package top.qiuli55.flux.mobile.core.database.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow
import top.qiuli55.flux.mobile.core.database.entity.ConversationEntity

@Dao
interface ConversationDao {

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(conversation: ConversationEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(conversations: List<ConversationEntity>)

    @Query(
        "SELECT * FROM conversations " +
            "WHERE device_id = :deviceId AND deleted_locally = 0 " +
            "ORDER BY updated_at DESC",
    )
    fun observeByDevice(deviceId: String): Flow<List<ConversationEntity>>

    @Query("SELECT * FROM conversations WHERE task_id = :taskId")
    fun observeById(taskId: String): Flow<ConversationEntity?>

    @Query("SELECT * FROM conversations WHERE task_id = :taskId")
    suspend fun getById(taskId: String): ConversationEntity?

    /** 用户删除后先本地隐藏，服务端确认后再物理删除（05 第 3.3 节）。 */
    @Query(
        "UPDATE conversations SET deleted_locally = :deleted, updated_at = :updatedAt " +
            "WHERE task_id = :taskId",
    )
    suspend fun setDeletedLocally(taskId: String, deleted: Boolean, updatedAt: Long)

    @Query("DELETE FROM conversations WHERE task_id = :taskId")
    suspend fun deleteById(taskId: String)

    @Query("DELETE FROM conversations")
    suspend fun clear()
}
