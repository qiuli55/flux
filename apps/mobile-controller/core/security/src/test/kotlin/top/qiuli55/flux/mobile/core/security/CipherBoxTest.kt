package top.qiuli55.flux.mobile.core.security

import javax.crypto.KeyGenerator
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class CipherBoxTest {

    private val cipherBox = SoftwareCipherBox()

    @Test
    fun `加密结果带 v1 前缀且可还原`() {
        val plaintext = "账号令牌-access".toByteArray(Charsets.UTF_8)
        val encrypted = cipherBox.encrypt(plaintext)

        assertTrue(encrypted.startsWith("v1:"))
        assertArrayEquals(plaintext, cipherBox.decrypt(encrypted))
    }

    @Test
    fun `相同明文每次加密 IV 不同`() {
        val plaintext = ByteArray(32) { it.toByte() }
        assertNotEquals(cipherBox.encrypt(plaintext), cipherBox.encrypt(plaintext))
    }

    @Test
    fun `密文被篡改时解密失败`() {
        val encrypted = cipherBox.encrypt("secret".toByteArray())
        val broken = encrypted.dropLast(1) + if (encrypted.last() == 'A') 'B' else 'A'
        try {
            cipherBox.decrypt(broken)
            fail("篡改后的密文不应解密成功")
        } catch (expected: SecretCipherException) {
            assertEquals("软件密文无法解开", expected.message)
        }
    }

    @Test
    fun `换一把密钥无法解密`() {
        val other = SoftwareCipherBox(KeyGenerator.getInstance("AES").apply { init(256) }.generateKey())
        val encrypted = cipherBox.encrypt("secret".toByteArray())
        try {
            other.decrypt(encrypted)
            fail("不同密钥不应解密成功")
        } catch (expected: SecretCipherException) {
            // 预期
        }
    }

    @Test
    fun `缺少前缀或 Base64 非法时抛出格式错误`() {
        try {
            cipherBox.decrypt("plain-text")
            fail("缺少 v1: 前缀应失败")
        } catch (expected: SecretCipherException) {
            assertTrue(expected.message.orEmpty().contains("v1:"))
        }
        try {
            cipherBox.decrypt("v1:not-base64!!")
            fail("非法 Base64 应失败")
        } catch (expected: SecretCipherException) {
            assertTrue(expected.message.orEmpty().contains("Base64"))
        }
    }

    @Test
    fun `格式解包拒绝过短的 IV`() {
        val packed = byteArrayOf(1, 0, 0, 0)
        val encoded = "v1:" + java.util.Base64.getEncoder().encodeToString(packed)
        try {
            V1CipherFormat.unpack(encoded)
            fail("IV 长度 1 应被拒绝")
        } catch (expected: SecretCipherException) {
            assertTrue(expected.message.orEmpty().contains("IV"))
        }
    }
}
