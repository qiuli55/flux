package top.qiuli55.flux.mobile.update

import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

/** Lists recent public releases without sending Flux account credentials. */
class UpdateChecker(
    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .build(),
    private val releasesUrl: String = RELEASES_URL,
) {
    fun fetch(): Result<UpdateManifest?> = runCatching {
        val request = Request.Builder()
            .url(releasesUrl)
            .header("Accept", "application/vnd.github+json")
            .header("Cache-Control", "no-cache")
            .build()
        client.newCall(request).execute().use { response ->
            if (!response.isSuccessful) error("GitHub 返回 HTTP ${response.code}")
            val body = response.body?.string() ?: error("GitHub 发布列表为空")
            UpdateJson.decodeFromString<List<GitHubRelease>>(body)
                .asSequence()
                .filterNot { it.draft || it.prerelease }
                .flatMap { release -> release.assets.asSequence().mapNotNull(release::manifestFor) }
                .maxByOrNull(UpdateManifest::versionCode)
        }
    }

    companion object {
        const val RELEASES_URL = "https://api.github.com/repos/$GITHUB_RELEASE_REPOSITORY/releases?per_page=30"
    }
}
