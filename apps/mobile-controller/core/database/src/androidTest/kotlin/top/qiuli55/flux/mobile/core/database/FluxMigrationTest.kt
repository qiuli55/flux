package top.qiuli55.flux.mobile.core.database

import androidx.room.testing.MigrationTestHelper
import androidx.sqlite.db.framework.FrameworkSQLiteOpenHelperFactory
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Ignore
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 迁移测试骨架（docs/ENGINEERING.md 5.5.3）。
 *
 * 当前版本 1 是初始版本，没有迁移，因此用例标记 `@Ignore`。加入第一个迁移时：
 *   1. 先在 `MIGRATIONS.md` 占号；
 *   2. 写 `migrations/Migration_1_2.kt` 并登记到 `FluxMigrations.all`；
 *   3. 去掉下面的 `@Ignore`，补 `1→2` 的表结构断言；
 *   4. 额外验证草稿与待发送队列迁移后完整（05 第 3.1 节）。
 *
 * 注意：本测试需要设备/模拟器（SQLCipher 原生库在 JVM 不可用）。
 */
@RunWith(AndroidJUnit4::class)
class FluxMigrationTest {

    @get:Rule
    val helper = MigrationTestHelper(
        InstrumentationRegistry.getInstrumentation(),
        FluxDatabase::class.java,
        emptyList(),
        FrameworkSQLiteOpenHelperFactory(),
    )

    @Test
    @Ignore("版本 1 为初始版本，暂无迁移")
    fun migrate1To2() {
        helper.createDatabase(TEST_DB, 1).close()
        // 迁移出现后：helper.runMigrationsAndValidate(TEST_DB, 2, true, *FluxMigrations.all)
    }

    private companion object {
        const val TEST_DB = "migration-test.db"
    }
}
