package top.qiuli55.flux.mobile.core.security

import java.time.Instant
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EncryptedTokenStoreTest {

    private class InMemoryTokenStorage(var value: String? = null) : TokenStorage {
        override suspend fun read(): String? = value
        override suspend fun write(value: String?) {
            this.value = value
        }
    }

    @Test
    fun `保存后可读回完整令牌`() = runBlocking {
        val storage = InMemoryTokenStorage()
        val store = EncryptedTokenStore(SoftwareCipherBox(), storage)
        val tokens = StoredTokens(
            accessToken = "access-1",
            refreshToken = "refresh-1",
            accessTokenExpiresAt = Instant.ofEpochSecond(1_800_000_000),
        )

        store.save(tokens)

        assertTrue(storage.value!!.startsWith("v1:"))
        assertEquals(tokens, store.read())
    }

    @Test
    fun `clear 删除密文`() = runBlocking {
        val storage = InMemoryTokenStorage()
        val store = EncryptedTokenStore(SoftwareCipherBox(), storage)
        store.save(StoredTokens("access", null, null))
        store.clear()

        assertNull(storage.value)
        assertNull(store.read())
    }

    @Test
    fun `密文损坏时删除密钥与密文并按未登录处理`() = runBlocking {
        val storage = InMemoryTokenStorage("v1:broken")
        var deleted = false
        val cipherBox = object : CipherBox {
            override fun encrypt(plaintext: ByteArray): String = "v1:x"
            override fun decrypt(encrypted: String): ByteArray = throw SecretCipherException("坏")
            override fun deleteKey() {
                deleted = true
            }
        }
        val store = EncryptedTokenStore(cipherBox, storage)

        assertNull(store.read())
        assertTrue(deleted)
        assertNull(storage.value)
    }

    @Test
    fun `能解密但内容不可解析时清掉密文`() = runBlocking {
        val cipherBox = SoftwareCipherBox()
        val storage = InMemoryTokenStorage(cipherBox.encrypt("not-a-token".toByteArray()))
        val store = EncryptedTokenStore(cipherBox, storage)

        assertNull(store.read())
        assertNull(storage.value)
    }

    @Test
    fun `没有密文时返回 null`() = runBlocking {
        assertNull(EncryptedTokenStore(SoftwareCipherBox(), InMemoryTokenStorage()).read())
    }
}
