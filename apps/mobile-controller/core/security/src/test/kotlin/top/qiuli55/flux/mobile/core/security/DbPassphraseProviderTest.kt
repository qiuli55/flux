package top.qiuli55.flux.mobile.core.security

import java.nio.file.Files
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class DbPassphraseProviderTest {

    private lateinit var dir: java.io.File
    private lateinit var cipherBox: SoftwareCipherBox
    private lateinit var provider: DbPassphraseProvider

    @Before
    fun setUp() {
        dir = Files.createTempDirectory("flux-dbkey").toFile()
        cipherBox = SoftwareCipherBox()
        provider = DbPassphraseProvider(cipherBox, dir)
    }

    @After
    fun tearDown() {
        dir.deleteRecursively()
    }

    @Test
    fun `首次生成 32 字节口令并写入文件`() {
        val result = provider.getOrCreate("abc123")

        assertTrue(result is DbPassphraseProvider.Result.Created)
        assertEquals(32, result.passphrase.size)
        assertTrue(provider.keyFile("abc123").isFile)
    }

    @Test
    fun `再次读取复用同一口令`() {
        val first = provider.getOrCreate("abc123")
        val second = provider.getOrCreate("abc123")

        assertTrue(second is DbPassphraseProvider.Result.Loaded)
        assertArrayEquals(first.passphrase, second.passphrase)
    }

    @Test
    fun `不同账号口令互不相同`() {
        val one = provider.getOrCreate("account-1")
        val two = provider.getOrCreate("account-2")

        assertTrue(!one.passphrase.contentEquals(two.passphrase))
        assertTrue(provider.keyFile("account-1").isFile)
        assertTrue(provider.keyFile("account-2").isFile)
    }

    @Test
    fun `口令文件损坏时重建并返回 Reset`() {
        provider.getOrCreate("abc123")
        provider.keyFile("abc123").writeText("v1:broken", Charsets.UTF_8)

        val result = provider.getOrCreate("abc123")

        assertTrue(result is DbPassphraseProvider.Result.Reset)
        assertEquals(32, result.passphrase.size)
        // 重建后的文件必须可再次读取。
        val reloaded = provider.getOrCreate("abc123")
        assertTrue(reloaded is DbPassphraseProvider.Result.Loaded)
        assertArrayEquals(result.passphrase, reloaded.passphrase)
    }

    @Test
    fun `delete 删除口令文件`() {
        provider.getOrCreate("abc123")
        assertTrue(provider.delete("abc123"))
        assertTrue(!provider.keyFile("abc123").exists())
    }
}
