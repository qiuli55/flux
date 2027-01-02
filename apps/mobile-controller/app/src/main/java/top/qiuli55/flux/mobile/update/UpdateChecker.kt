package top.qiuli55.flux.mobile.update

import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.IOException
import java.util.concurrent.TimeUnit

internal class ReleaseHttpError(val status: Int) : IOException("GitHub HTTP $status")

internal fun checkFailureHint(error: Throwable): String = when ((error as? ReleaseHttpError)?.status) {
    403 -> "GitHub 暂时拒绝了更新检查（403），可稍后重试。"
    429 -> "GitHub 请求过于频繁，请稍后重试。"
    else -> "暂时无法检查更新，请检查网络后重试。"
}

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
            if (!response.isSuccessful) throw ReleaseHttpError(response.code)
            val body = response.body?.string() ?: error("GitHub 发布列表为空")
            UpdateJson.decodeFromString<List<GitHubRelease>>(body)
                .asSequence()
                .filterNot { it.draft || it.prerelease }
                .flatMap { release -> release.assets.asSequence().mapNotNull(release::manifestFor) }
                .maxByOrNull(UpdateManifest::versionCode)
        }
    }

    companion object {
        const val RELEASES_PAGE = "https://github.com/$GITHUB_RELEASE_REPOSITORY/releases"
        const val RELEASES_URL = "https://api.github.com/repos/$GITHUB_RELEASE_REPOSITORY/releases?per_page=30"
    }
}
