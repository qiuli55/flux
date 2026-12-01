package top.qiuli55.flux.mobile.core.security

import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * 纯 JVM 的 AES-256-GCM 实现，仅用于单元测试。
 *
 * 与 [KeystoreCipherBox] 使用相同的 `v1:` 字节格式，便于验证 [EncryptedTokenStore]、
 * [DbPassphraseProvider] 的打包与解析逻辑；生产路径不构造本类。
 */
class SoftwareCipherBox(
    private val key: SecretKey = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey(),
) : CipherBox {

    override fun encrypt(plaintext: ByteArray): String {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, key)
        return V1CipherFormat.pack(cipher.iv, cipher.doFinal(plaintext))
    }

    override fun decrypt(encrypted: String): ByteArray {
        val (iv, ciphertext) = V1CipherFormat.unpack(encrypted)
        return try {
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(V1CipherFormat.TAG_BITS, iv))
            cipher.doFinal(ciphertext)
        } catch (error: java.security.GeneralSecurityException) {
            throw SecretCipherException("软件密文无法解开", error)
        }
    }

    private companion object {
        const val TRANSFORMATION = "AES/GCM/NoPadding"
    }
}
