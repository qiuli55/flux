package top.qiuli55.flux.mobile.core.database.dao

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import kotlinx.coroutines.flow.Flow
import top.qiuli55.flux.mobile.core.database.entity.ComposerDraftEntity

@Dao
interface ComposerDraftDao {

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(draft: ComposerDraftEntity)

    @Query("SELECT * FROM composer_drafts WHERE scope_key = :scopeKey")
    fun observe(scopeKey: String): Flow<ComposerDraftEntity?>

    @Query("SELECT * FROM composer_drafts WHERE scope_key = :scopeKey")
    suspend fun get(scopeKey: String): ComposerDraftEntity?

    @Query("SELECT * FROM composer_drafts ORDER BY updated_at DESC")
    suspend fun getAll(): List<ComposerDraftEntity>

    @Query("SELECT COUNT(*) FROM composer_drafts")
    suspend fun count(): Int

    @Query("DELETE FROM composer_drafts WHERE scope_key = :scopeKey")
    suspend fun delete(scopeKey: String)

    @Query("DELETE FROM composer_drafts")
    suspend fun clear()
}
