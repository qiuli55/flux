package top.qiuli55.flux.mobile.core.database

import androidx.room.Room
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Before
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

/**
 * DAO 测试基类：Robolectric + Room **不加密**内存库。
 *
 * SQLCipher 原生库在 JVM 不可用，因此这里不经过 [FluxDatabaseFactory]。
 * 详见模块 README「测试说明」。
 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
abstract class DatabaseTestBase {

    protected lateinit var database: FluxDatabase

    @Before
    fun createDatabase() {
        database = Room.inMemoryDatabaseBuilder(
            RuntimeEnvironment.getApplication(),
            FluxDatabase::class.java,
        )
            .allowMainThreadQueries()
            .build()
    }

    @After
    fun closeDatabase() {
        database.close()
    }

    protected fun <T> Flow<T>.firstValue(): T = runBlocking { first() }
}
