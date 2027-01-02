package top.qiuli55.flux.mobile.core.database.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow
import top.qiuli55.flux.mobile.core.database.entity.PendingOperationEntity

@Dao
interface PendingOperationDao {

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(operation: PendingOperationEntity)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(operations: List<PendingOperationEntity>)

    @Query("SELECT * FROM pending_operations WHERE operation_id = :operationId")
    fun observeById(operationId: String): Flow<PendingOperationEntity?>

    @Query("SELECT * FROM pending_operations WHERE operation_id = :operationId")
    suspend fun getById(operationId: String): PendingOperationEntity?

    @Query("SELECT * FROM pending_operations ORDER BY created_at ASC")
    fun observeAll(): Flow<List<PendingOperationEntity>>

    /**
     * 本地「待发送消息」：只包含可能进入发送队列的操作类型，排除已成功/已取消的项。
     *
     * 账号服务队列接口未就绪前，`LocalQueuedTaskRepository` 用它作为队列视图（5.2.7 第 5 条）。
     */
    @Query(
        "SELECT * FROM pending_operations " +
            "WHERE kind IN ('create_task', 'send_message', 'continue', 'resume', 'organize', 'extract') " +
            "AND state IN ('queued', 'blocked', 'in_flight', 'unknown') " +
            "ORDER BY created_at ASC",
    )
    fun observePendingMessages(): Flow<List<PendingOperationEntity>>

    @Query(
        "UPDATE pending_operations SET state = :state, updated_at = :updatedAt " +
            "WHERE operation_id = :operationId",
    )
    suspend fun updateState(operationId: String, state: String, updatedAt: Long)

    @Query(
        "UPDATE pending_operations SET state = :state, result_json = :resultJson, " +
            "error_code = :errorCode, error_message = :errorMessage, updated_at = :updatedAt " +
            "WHERE operation_id = :operationId",
    )
    suspend fun updateResult(
        operationId: String,
        state: String,
        resultJson: String?,
        errorCode: String?,
        errorMessage: String?,
        updatedAt: Long,
    )

    @Query("UPDATE pending_operations SET attempts = attempts + 1, updated_at = :updatedAt WHERE operation_id = :operationId")
    suspend fun incrementAttempts(operationId: String, updatedAt: Long)

    /** 进程启动时 in_flight 一律改为 unknown（请求可能已到达服务端，05 第 9.2 节）。 */
    @Query("UPDATE pending_operations SET state = 'unknown', updated_at = :updatedAt WHERE state = 'in_flight'")
    suspend fun markInFlightUnknown(updatedAt: Long)

    /** `succeeded`、`cancelled` 保留 7 天后删除（05 第 9.3 节）。 */
    @Query(
        "DELETE FROM pending_operations " +
            "WHERE state IN ('succeeded', 'cancelled') AND updated_at < :cutoff",
    )
    suspend fun deleteFinishedBefore(cutoff: Long)

    @Query("DELETE FROM pending_operations WHERE operation_id = :operationId")
    suspend fun deleteById(operationId: String)

    @Query("DELETE FROM pending_operations")
    suspend fun clear()
}
