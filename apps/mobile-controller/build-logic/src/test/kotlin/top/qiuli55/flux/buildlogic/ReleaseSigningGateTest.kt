package top.qiuli55.flux.buildlogic

import org.gradle.api.GradleException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** FE-20：签名门禁纯函数单测。 */
class ReleaseSigningGateTest {

    private val completeInputs = ReleaseSigningInputs(
        keystorePath = ReleaseSigningGate.DEFAULT_KEYSTORE_PATH,
        keystoreExists = true,
        storePassword = "store-secret",
        keyAlias = "release-alias",
        keyPassword = "key-secret",
    )

    @Test
    fun `keystore exists and credentials present passes`() {
        assertTrue(ReleaseSigningGate.problems(completeInputs).isEmpty())
        ReleaseSigningGate.requireReady(completeInputs)
    }

    @Test
    fun `missing keystore fails with path in message`() {
        val problems = ReleaseSigningGate.problems(
            completeInputs.copy(keystoreExists = false, keystorePath = "/nonexistent/flux.jks")
        )
        assertEquals(1, problems.size)
        assertTrue(problems.single().contains("/nonexistent/flux.jks"))
    }

    @Test
    fun `missing passwords and alias fail`() {
        val problems = ReleaseSigningGate.problems(
            completeInputs.copy(storePassword = null, keyAlias = "", keyPassword = " ")
        )
        assertEquals(3, problems.size)
        assertTrue(problems.any { it.contains("FLUX_KEYSTORE_PASSWORD") })
        assertTrue(problems.any { it.contains("FLUX_KEY_ALIAS") })
        assertTrue(problems.any { it.contains("FLUX_KEY_PASSWORD") })
    }

    @Test
    fun `failure message never contains secret values`() {
        val secretStore = "do-not-print-store"
        val secretKey = "do-not-print-key"
        val inputs = completeInputs.copy(
            keystoreExists = false,
            storePassword = secretStore,
            keyPassword = secretKey,
        )
        try {
            ReleaseSigningGate.requireReady(inputs)
            fail("缺少 keystore 时应当失败")
        } catch (expected: GradleException) {
            val message = expected.message.orEmpty()
            assertFalse(message.contains(secretStore))
            assertFalse(message.contains(secretKey))
            assertTrue(message.contains("FLUX_KEYSTORE_PATH"))
        }
    }

    @Test
    fun `debug and non distribution release tasks do not trigger gate`() {
        val notGated = listOf(
            ":app:assembleDebug",
            ":app:testDebugUnitTest",
            ":app:lintDebug",
            ":app:minifyReleaseWithR8",
            ":app:lintRelease",
            ":app:testReleaseUnitTest",
            // minifyReleaseWithR8 会拉起这两个 release 任务，但它们不签名。
            ":app:packageReleaseResources",
            ":app:processReleaseManifestForPackage",
        )
        notGated.forEach { task ->
            assertFalse("$task 不应触发签名门禁", ReleaseSigningGate.isReleaseDistributionTask(task))
        }
    }

    @Test
    fun `release assemble bundle package and sign tasks trigger gate`() {
        val gated = listOf(
            ":app:assembleRelease",
            ":app:packageRelease",
            ":app:bundleRelease",
            ":app:signReleaseBundle",
            ":app:assembleFluxRelease",
        )
        gated.forEach { task ->
            assertTrue("$task 应触发签名门禁", ReleaseSigningGate.isReleaseDistributionTask(task))
        }
    }

    @Test
    fun `resolve prefers environment over signing properties`() {
        val inputs = ReleaseSigningGate.resolve(
            environment = mapOf(
                "FLUX_KEYSTORE_PATH" to "/env/release.jks",
                "FLUX_KEYSTORE_PASSWORD" to "env-store",
                "FLUX_KEY_ALIAS" to "env-alias",
                "FLUX_KEY_PASSWORD" to "env-key",
            ),
            signingProperties = mapOf(
                "storeFile" to "/props/release.jks",
                "storePassword" to "props-store",
                "keyAlias" to "props-alias",
                "keyPassword" to "props-key",
            ),
            keystoreExists = { path -> path == "/env/release.jks" },
        )
        assertEquals("/env/release.jks", inputs.keystorePath)
        assertTrue(inputs.keystoreExists)
        assertEquals("env-store", inputs.storePassword)
        assertEquals("env-alias", inputs.keyAlias)
        assertEquals("env-key", inputs.keyPassword)
    }

    @Test
    fun `resolve falls back to signing properties and never to debug defaults`() {
        val inputs = ReleaseSigningGate.resolve(
            environment = emptyMap(),
            signingProperties = mapOf(
                "storeFile" to "/props/release.jks",
                "storePassword" to "props-store",
                "keyAlias" to "props-alias",
                "keyPassword" to "props-key",
            ),
            keystoreExists = { false },
        )
        assertEquals("/props/release.jks", inputs.keystorePath)
        assertEquals("props-store", inputs.storePassword)
        assertEquals("props-alias", inputs.keyAlias)
        assertEquals("props-key", inputs.keyPassword)

        val empty = ReleaseSigningGate.resolve(
            environment = emptyMap(),
            signingProperties = emptyMap(),
            keystoreExists = { false },
        )
        assertEquals(ReleaseSigningGate.DEFAULT_KEYSTORE_PATH, empty.keystorePath)
        assertNull(empty.storePassword)
        assertNull(empty.keyAlias)
        assertNull(empty.keyPassword)
    }
}
