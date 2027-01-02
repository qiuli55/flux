package top.qiuli55.flux.mobile.core.database.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow
import top.qiuli55.flux.mobile.core.database.entity.ExecutionSelectionEntity

@Dao
interface ExecutionSelectionDao {

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(selection: ExecutionSelectionEntity)

    @Query("SELECT * FROM execution_selections WHERE scope_key = :scopeKey")
    fun observe(scopeKey: String): Flow<ExecutionSelectionEntity?>

    @Query("SELECT * FROM execution_selections WHERE scope_key = :scopeKey")
    suspend fun get(scopeKey: String): ExecutionSelectionEntity?

    @Query("DELETE FROM execution_selections WHERE scope_key = :scopeKey")
    suspend fun delete(scopeKey: String)

    @Query("DELETE FROM execution_selections")
    suspend fun clear()
}
