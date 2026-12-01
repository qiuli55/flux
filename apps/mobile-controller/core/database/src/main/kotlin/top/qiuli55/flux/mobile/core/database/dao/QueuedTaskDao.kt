package top.qiuli55.flux.mobile.core.database.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow
import top.qiuli55.flux.mobile.core.database.entity.QueuedTaskEntity

/** `queued_tasks` 镜像缓存（docs/ENGINEERING.md 5.2.7 第 4 条）。 */
@Dao
interface QueuedTaskDao {

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(tasks: List<QueuedTaskEntity>)

    @Query("SELECT * FROM queued_tasks ORDER BY created_at ASC")
    fun observeAll(): Flow<List<QueuedTaskEntity>>

    @Query("SELECT * FROM queued_tasks WHERE queue_id = :queueId")
    fun observeById(queueId: String): Flow<QueuedTaskEntity?>

    @Query("SELECT * FROM queued_tasks WHERE queue_id = :queueId")
    suspend fun getById(queueId: String): QueuedTaskEntity?

    @Query("DELETE FROM queued_tasks WHERE queue_id = :queueId")
    suspend fun deleteById(queueId: String)

    @Query("DELETE FROM queued_tasks")
    suspend fun clear()

    // 用服务端返回的完整列表替换镜像时，由调用方在 FluxDatabase.withTransaction 内
    // 组合 clear() + upsertAll()，避免 Room 对接口默认方法的 @Transaction 支持差异。
}
