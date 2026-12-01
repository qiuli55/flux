package top.qiuli55.flux.mobile.core.security

import java.io.File
import java.security.SecureRandom

/**
 * 数据库口令的生成、包裹与读取（05 第 3.1、5.2 节）。
 *
 * 口令是 32 字节随机数；用 Keystore 密钥 `flux.db.wrap.v1`（[KeystoreCipherBox.ALIAS_DB_WRAP]）
 * 以 AES-256-GCM 包裹后存到 `<noBackupFilesDir>/db-key-{accountHash}.bin`。
 * 一个账号一个口令文件，退出登录时随数据库删除。
 */
class DbPassphraseProvider(
    private val cipherBox: CipherBox,
    private val noBackupDir: File,
    private val random: SecureRandom = SecureRandom(),
) {

    /**
     * 读取或创建口令。
     *
     * 文件存在但无法解开或长度不对时，删除口令文件与 Keystore 密钥并重建；返回 [Result.Reset]，
     * 调用方必须同时删除该账号的数据库文件（05 第 3.1 节「口令无法解开」）。
     */
    fun getOrCreate(accountHash: String): Result {
        val file = keyFile(accountHash)
        if (file.isFile) {
            try {
                val passphrase = cipherBox.decrypt(file.readText(Charsets.UTF_8))
                if (passphrase.size == PASSPHRASE_BYTES) {
                    return Result.Loaded(passphrase)
                }
            } catch (error: SecretCipherException) {
                // 落到下面的重置分支。
            }
            file.delete()
            cipherBox.deleteKey()
            return Result.Reset(createAndStore(file))
        }
        return Result.Created(createAndStore(file))
    }

    /** 删除口令文件（账号退出时调用；Keystore 密钥由 [CipherBox.deleteKey] 单独处理）。 */
    fun delete(accountHash: String): Boolean = keyFile(accountHash).delete()

    fun keyFile(accountHash: String): File = File(noBackupDir, "db-key-$accountHash.bin")

    private fun createAndStore(file: File): ByteArray {
        val passphrase = ByteArray(PASSPHRASE_BYTES).also(random::nextBytes)
        file.parentFile?.mkdirs()
        file.writeText(cipherBox.encrypt(passphrase), Charsets.UTF_8)
        return passphrase
    }

    sealed interface Result {
        val passphrase: ByteArray

        /** 复用已有口令。 */
        data class Loaded(override val passphrase: ByteArray) : Result

        /** 首次创建口令。 */
        data class Created(override val passphrase: ByteArray) : Result

        /** 旧口令无法解开，已重建；调用方需删除数据库文件。 */
        data class Reset(override val passphrase: ByteArray) : Result
    }

    companion object {
        /** SQLCipher 口令长度（05 第 3.1 节）。 */
        const val PASSPHRASE_BYTES = 32

        /**
         * 生产组合：Keystore 密钥 `flux.db.wrap.v1`。
         *
         * [noBackupDir] 传 `context.noBackupFilesDir`（05 第 3.1 节）。
         */
        fun usingKeystore(noBackupDir: File): DbPassphraseProvider =
            DbPassphraseProvider(KeystoreCipherBox(KeystoreCipherBox.ALIAS_DB_WRAP), noBackupDir)
    }
}
