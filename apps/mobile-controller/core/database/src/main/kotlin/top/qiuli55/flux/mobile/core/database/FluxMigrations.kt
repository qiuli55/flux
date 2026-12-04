package top.qiuli55.flux.mobile.core.database

import androidx.room.migration.Migration

/**
 * 所有数据库迁移的登记处。
 *
 * 规则（docs/ENGINEERING.md 5.5.3）：
 *   * 迁移编号串行申请：先在 `MIGRATIONS.md` 追加一行占号，FE-04 审过再写代码；
 *   * 类名 `Migration_{N}_{N+1}`，文件 `migrations/Migration_{N}_{N+1}.kt`；
 *   * 每个迁移都有 `MigrationTestHelper` 测试。
 *
 * 当前版本 1 为初始版本，尚无迁移。
 */
object FluxMigrations {
    val all: Array<Migration> = emptyArray()
}
