package top.qiuli55.flux.mobile.core.database

import androidx.room.Database
import androidx.room.RoomDatabase
import top.qiuli55.flux.mobile.core.database.dao.ComposerDraftDao
import top.qiuli55.flux.mobile.core.database.dao.ConversationDao
import top.qiuli55.flux.mobile.core.database.dao.ExecutionSelectionDao
import top.qiuli55.flux.mobile.core.database.dao.MessageDao
import top.qiuli55.flux.mobile.core.database.dao.PendingOperationDao
import top.qiuli55.flux.mobile.core.database.dao.QueuedTaskDao
import top.qiuli55.flux.mobile.core.database.entity.ComposerDraftEntity
import top.qiuli55.flux.mobile.core.database.entity.ConversationEntity
import top.qiuli55.flux.mobile.core.database.entity.ExecutionSelectionEntity
import top.qiuli55.flux.mobile.core.database.entity.MessageEntity
import top.qiuli55.flux.mobile.core.database.entity.PendingOperationEntity
import top.qiuli55.flux.mobile.core.database.entity.QueuedTaskEntity

/**
 * Flux 本地数据库（一个账号一个加密库）。
 *
 * 版本从 1 开始；改表必须写 `Migration` 并先在 `MIGRATIONS.md` 占号。
 * **禁止** `fallbackToDestructiveMigration`：迁移失败不能静默丢草稿与待发送队列。
 */
@Database(
    entities = [
        ConversationEntity::class,
        MessageEntity::class,
        ComposerDraftEntity::class,
        PendingOperationEntity::class,
        ExecutionSelectionEntity::class,
        QueuedTaskEntity::class,
    ],
    version = FluxDatabase.VERSION,
    exportSchema = true,
)
abstract class FluxDatabase : RoomDatabase() {

    abstract fun conversationDao(): ConversationDao

    abstract fun messageDao(): MessageDao

    abstract fun composerDraftDao(): ComposerDraftDao

    abstract fun pendingOperationDao(): PendingOperationDao

    abstract fun executionSelectionDao(): ExecutionSelectionDao

    abstract fun queuedTaskDao(): QueuedTaskDao

    companion object {
        /** 初始版本；以后每次改表 +1（docs/ENGINEERING.md 5.5.3）。 */
        const val VERSION = 1

        /** 文件名 `flux-{accountHash}.db`，不同账号互不可见（05 第 3.1 节）。 */
        fun databaseName(accountHash: String): String = "flux-$accountHash.db"
    }
}
