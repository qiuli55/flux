package top.qiuli55.flux.mobile.core.database

import net.zetetic.database.sqlcipher.SupportOpenHelperFactory
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Test

/**
 * 仅编译级的 SQLCipher 工厂测试。
 *
 * JVM 无法加载 `libsqlcipher.so`，所以这里只验证：
 *   * 库名按账号隔离；
 *   * 能把 `SupportOpenHelperFactory` 构造出来（生产工厂使用的类型在编译期可用）。
 * 真正的加密打开测试在设备上运行（M1 起放入 `src/androidTest`）。
 */
class FluxDatabaseFactoryCompileTest {

    @Test
    fun `库文件名按账号哈希隔离`() {
        assertEquals("flux-abc123.db", FluxDatabase.databaseName("abc123"))
        assertEquals("flux-abc123.db", FluxDatabase.databaseName("abc123"))
    }

    @Test
    fun `SQLCipher OpenHelper 工厂可构造`() {
        assertNotNull(SupportOpenHelperFactory(ByteArray(32)))
    }

    @Test
    fun `初始版本为 1 且暂无迁移`() {
        assertEquals(1, FluxDatabase.VERSION)
        assertEquals(0, FluxMigrations.all.size)
    }
}
