package top.qiuli55.flux.mobile.core.security

import android.os.Build
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.security.keystore.StrongBoxUnavailableException
import java.security.GeneralSecurityException
import java.security.KeyStore
import java.security.ProviderException
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Android Keystore 的 AES-256-GCM 实现（05 第 5.2 节）。
 *
 * 参数：AES 256 位、`PURPOSE_ENCRYPT | PURPOSE_DECRYPT`、GCM/NoPadding、每次加密新 IV、
 * 认证标签 128 位、不要求用户验证、不要求解锁设备、不可导出。
 * API 28+ 优先 StrongBox，设备不支持时退回 TEE。
 */
class KeystoreCipherBox(
    private val alias: String,
) : CipherBox {

    override fun encrypt(plaintext: ByteArray): String {
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        return V1CipherFormat.pack(cipher.iv, cipher.doFinal(plaintext))
    }

    override fun decrypt(encrypted: String): ByteArray {
        val (iv, ciphertext) = V1CipherFormat.unpack(encrypted)
        return try {
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(V1CipherFormat.TAG_BITS, iv))
            cipher.doFinal(ciphertext)
        } catch (error: GeneralSecurityException) {
            // AEADBadTagException / KeyPermanentlyInvalidatedException / InvalidKeyException：
            // 统一交给调用方按「未登录」处理（05 第 5.3 节）。
            throw SecretCipherException("Keystore 密文无法解开", error)
        } catch (error: ProviderException) {
            throw SecretCipherException("Keystore 提供方失败", error)
        }
    }

    override fun deleteKey() {
        runCatching {
            val keyStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
            if (keyStore.containsAlias(alias)) {
                keyStore.deleteEntry(alias)
            }
        }
    }

    private fun getOrCreateKey(): SecretKey {
        val keyStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        (keyStore.getKey(alias, null) as? SecretKey)?.let { return it }

        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            try {
                generateKey(strongBox = true)
            } catch (error: StrongBoxUnavailableException) {
                generateKey(strongBox = false)
            } catch (error: ProviderException) {
                // 部分厂商在无 StrongBox 时抛 ProviderException 而不是 StrongBoxUnavailableException。
                generateKey(strongBox = false)
            }
        } else {
            generateKey(strongBox = false)
        }
    }

    private fun generateKey(strongBox: Boolean): SecretKey {
        val builder = KeyGenParameterSpec.Builder(
            alias,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .setUserAuthenticationRequired(false)
        if (strongBox) {
            builder.setIsStrongBoxBacked(true)
        }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        generator.init(builder.build())
        return generator.generateKey()
    }

    companion object {
        /** 账号会话令牌（access / refresh）的 Keystore 别名。 */
        const val ALIAS_SESSION = "flux.session.v1"

        /** 数据库口令包裹密钥的 Keystore 别名。 */
        const val ALIAS_DB_WRAP = "flux.db.wrap.v1"

        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
    }
}
