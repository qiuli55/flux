package top.qiuli55.flux.mobile.core.security

import java.util.Base64

/**
 * 对称加密抽象。
 *
 * 生产实现是 [KeystoreCipherBox]（Android Keystore AES-256-GCM）；JVM 单测用
 * [SoftwareCipherBox]。密文格式沿用参考 App `SettingsStore.kt` 的 `v1:` 格式：
 * `v1:` + Base64(`ivLen ‖ iv ‖ ciphertext`)。
 */
interface CipherBox {
    /** 加密并返回 `v1:` 开头的可存储字符串。 */
    fun encrypt(plaintext: ByteArray): String

    /** 解密 [encrypted]；格式错误或认证失败时抛 [SecretCipherException]。 */
    fun decrypt(encrypted: String): ByteArray

    /**
     * 删除底层密钥（仅 Keystore 实现有意义）。
     *
     * 05 第 5.3 节：解密失败时删除对应密钥与密文；软件实现没有持久密钥，保持空操作。
     */
    fun deleteKey() = Unit
}

/** 密文无法解开：格式错误、KeyStore 密钥失效或 GCM 认证失败。 */
class SecretCipherException(
    message: String,
    cause: Throwable? = null,
) : Exception(message, cause)

/** 兼容 `v1:` 格式的打包/解包；与参考 App `SettingsStore.kt` 的字节布局一致。 */
internal object V1CipherFormat {
    const val PREFIX = "v1:"

    const val IV_LENGTH = 12
    const val TAG_BITS = 128

    fun isV1(encoded: String): Boolean = encoded.startsWith(PREFIX)

    /** ivLen（1 字节）‖ iv ‖ ciphertext，整体 Base64（无换行）。 */
    fun pack(iv: ByteArray, ciphertext: ByteArray): String {
        require(iv.size in 12..16) { "IV 长度必须在 12..16 字节" }
        val packed = ByteArray(1 + iv.size + ciphertext.size)
        packed[0] = iv.size.toByte()
        iv.copyInto(packed, destinationOffset = 1)
        ciphertext.copyInto(packed, destinationOffset = 1 + iv.size)
        return PREFIX + Base64.getEncoder().encodeToString(packed)
    }

    /** 返回 iv 与密文；不合格式时抛 [SecretCipherException]。 */
    fun unpack(encoded: String): Pair<ByteArray, ByteArray> {
        if (!isV1(encoded)) {
            throw SecretCipherException("密文缺少 v1: 前缀")
        }
        val packed = try {
            Base64.getDecoder().decode(encoded.removePrefix(PREFIX))
        } catch (error: IllegalArgumentException) {
            throw SecretCipherException("密文不是合法 Base64", error)
        }
        if (packed.isEmpty()) {
            throw SecretCipherException("密文为空")
        }
        val ivLength = packed[0].toInt() and 0xFF
        if (ivLength !in 12..16 || packed.size <= 1 + ivLength) {
            throw SecretCipherException("密文 IV 长度非法：$ivLength")
        }
        val iv = packed.copyOfRange(1, 1 + ivLength)
        val ciphertext = packed.copyOfRange(1 + ivLength, packed.size)
        return iv to ciphertext
    }
}
