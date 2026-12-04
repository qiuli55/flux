package top.qiuli55.flux.mobile.core.database.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow
import top.qiuli55.flux.mobile.core.database.entity.MessageEntity

@Dao
interface MessageDao {

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(message: MessageEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(messages: List<MessageEntity>)

    /** 本地未发出消息（seq = null）排在服务端消息之后（05 第 3.4 节）。 */
    @Query(
        "SELECT * FROM messages WHERE task_id = :taskId " +
            "ORDER BY CASE WHEN seq IS NULL THEN 1 ELSE 0 END, seq, created_at",
    )
    fun observeByTask(taskId: String): Flow<List<MessageEntity>>

    @Query("SELECT * FROM messages WHERE task_id = :taskId ORDER BY created_at ASC")
    suspend fun getByTask(taskId: String): List<MessageEntity>

    @Query("SELECT * FROM messages WHERE local_id = :localId")
    suspend fun getById(localId: String): MessageEntity?

    @Query("SELECT * FROM messages WHERE client_message_id = :clientMessageId LIMIT 1")
    suspend fun getByClientMessageId(clientMessageId: String): MessageEntity?

    /** 新对话创建成功后把首条消息的临时归属改为任务 ID（05 第 8.1 节）。 */
    @Query(
        "UPDATE messages SET task_id = :taskId, draft_scope = NULL " +
            "WHERE draft_scope = :draftScope",
    )
    suspend fun assignDraftToTask(draftScope: String, taskId: String)

    @Query("DELETE FROM messages WHERE task_id = :taskId")
    suspend fun deleteByTask(taskId: String)

    @Query("DELETE FROM messages WHERE local_id = :localId")
    suspend fun deleteById(localId: String)

    @Query("DELETE FROM messages")
    suspend fun clear()
}
