package top.qiuli55.flux.mobile.core.database

import android.content.Context
import androidx.room.Room
import java.util.concurrent.atomic.AtomicBoolean
import net.zetetic.database.sqlcipher.SupportOpenHelperFactory

/**
 * 生产路径的数据库工厂：Room + SQLCipher。
 *
 * 一个账号一个库文件 `flux-{accountHash}.db`，口令由 `DbPassphraseProvider` 提供
 * （32 字节随机数，Keystore `flux.db.wrap.v1` 包裹）。**不提供**未加密的降级路径。
 *
 * 注意：
 *   * SQLCipher 原生库必须在打开数据库前加载；
 *   * 不使用 `fallbackToDestructiveMigration`；
 *   * 口令无法解开时由上层删除库文件与口令文件后重建（05 第 3.1 节）。
 */
object FluxDatabaseFactory {

    private val sqlCipherLoaded = AtomicBoolean(false)

    fun create(
        context: Context,
        accountHash: String,
        passphrase: ByteArray,
    ): FluxDatabase {
        require(accountHash.isNotBlank()) { "accountHash 不能为空" }
        require(passphrase.isNotEmpty()) { "SQLCipher 口令不能为空" }
        ensureSqlCipherLoaded()

        return Room.databaseBuilder(
            context.applicationContext,
            FluxDatabase::class.java,
            FluxDatabase.databaseName(accountHash),
        )
            .openHelperFactory(SupportOpenHelperFactory(passphrase))
            .addMigrations(*FluxMigrations.all)
            .build()
    }

    /**
     * 加载 `libsqlcipher.so`。
     *
     * 只加载一次；JVM 单测不会调用本方法（SQLCipher 原生库在 JVM 不可用），
     * DAO 测试改用不加密的 Room 内存库，见 README。
     */
    internal fun ensureSqlCipherLoaded() {
        if (sqlCipherLoaded.compareAndSet(false, true)) {
            System.loadLibrary("sqlcipher")
        }
    }
}
