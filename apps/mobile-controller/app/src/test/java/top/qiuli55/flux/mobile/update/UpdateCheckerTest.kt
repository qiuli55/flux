package top.qiuli55.flux.mobile.update

import kotlinx.serialization.encodeToString
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdateCheckerTest {
    private val digest = "ab".repeat(32)

    @Test
    fun `selects highest versionCode of verified stable Android assets`() {
        MockWebServer().use { server ->
            server.enqueue(
                MockResponse().setBody(
                    UpdateJson.encodeToString(
                        listOf(
                            GitHubRelease("desktop-v4.0.0"),
                            release("0.9.22", 1007).copy(prerelease = true),
                            release("0.9.23", 1008).copy(draft = true),
                            release("0.9.20", 1005),
                            release("0.9.21", 1006),
                        ),
                    ),
                ),
            )

            val update = UpdateChecker(releasesUrl = server.url("/releases").toString()).fetch().getOrThrow()!!
            assertEquals(1006, update.versionCode)
            assertEquals("0.9.21", update.versionName)
            assertEquals(digest, update.sha256)
            assertTrue(update.isNewerThan(1005))
            assertFalse(update.isNewerThan(1006))
            assertNull(server.takeRequest().getHeader("Authorization"))
        }
    }

    @Test
    fun `ignores unverified or off-repository downloads`() {
        MockWebServer().use { server ->
            val release = release("0.9.21", 1006)
            val asset = release.assets.single()
            server.enqueue(
                MockResponse().setBody(
                    UpdateJson.encodeToString(
                        listOf(release.copy(assets = listOf(
                            asset.copy(digest = null),
                            asset.copy(url = asset.url.replace("qiuli55/flux", "another/flux")),
                            asset.copy(url = asset.url.replace("github.com", "example.com")),
                            asset.copy(state = "starter"),
                        ))),
                    ),
                ),
            )

            assertNull(UpdateChecker(releasesUrl = server.url("/releases").toString()).fetch().getOrThrow())
        }
    }

    @Test
    fun `reports API errors for retry`() {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setResponseCode(429))
            val result = UpdateChecker(releasesUrl = server.url("/releases").toString()).fetch()
            assertTrue(result.isFailure)
        }
    }

    @Test
    fun restrictedGitHubIsNotReportedAsCurrentOrAutomaticallyRetried() {
        MockWebServer().use { server ->
            for (code in listOf(403, 429, 503)) {
                server.enqueue(MockResponse().setResponseCode(code))
                val checker = UpdateChecker(releasesUrl = server.url("/releases").toString())
                val error = checker.fetch().exceptionOrNull() as ReleaseHttpError
                assertEquals(code, error.status)
                assertFalse(checkFailureHint(error).contains("最新版本"))
                if (code == 403) assertTrue(checkFailureHint(error).contains("403"))
                assertNull(server.takeRequest().getHeader("Authorization"))
            }
            assertEquals(3, server.requestCount)
            assertEquals("https://github.com/qiuli55/flux/releases", UpdateChecker.RELEASES_PAGE)
        }
    }

    private fun release(version: String, code: Int): GitHubRelease {
        val tag = "v$version"
        val name = "flux-mobile-$version-vc$code.apk"
        return GitHubRelease(
            tag = tag,
            assets = listOf(
                GitHubAsset(
                    name = name,
                    url = "https://github.com/qiuli55/flux/releases/download/$tag/$name",
                    digest = "sha256:$digest",
                    size = 12_604_019,
                    state = "uploaded",
                ),
            ),
        )
    }
}
