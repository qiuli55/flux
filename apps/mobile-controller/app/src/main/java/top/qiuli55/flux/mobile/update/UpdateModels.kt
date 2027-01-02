package top.qiuli55.flux.mobile.update

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

const val GITHUB_RELEASE_REPOSITORY = "qiuli55/flux"

val UpdateJson = Json { ignoreUnknownKeys = true }

private val ANDROID_ASSET = Regex("""flux-mobile-([0-9]+(?:\.[0-9]+){2})-vc([1-9][0-9]*)\.apk""")
private val SHA256 = Regex("""sha256:([a-fA-F0-9]{64})""")

@Serializable
internal data class GitHubRelease(
    @SerialName("tag_name") val tag: String,
    val draft: Boolean = false,
    val prerelease: Boolean = false,
    @SerialName("published_at") val publishedAt: String? = null,
    val body: String? = null,
    val assets: List<GitHubAsset> = emptyList(),
) {
    fun manifestFor(asset: GitHubAsset): UpdateManifest? {
        val match = ANDROID_ASSET.matchEntire(asset.name) ?: return null
        val (versionName, code) = match.destructured
        val versionCode = code.toIntOrNull() ?: return null
        val url = asset.url.toHttpUrlOrNull() ?: return null
        val expectedPath = GITHUB_RELEASE_REPOSITORY.split('/') + listOf("releases", "download", tag, asset.name)
        if (!url.isHttps || url.host != "github.com" || url.port != 443 ||
            url.username.isNotEmpty() || url.password.isNotEmpty() ||
            url.query != null || url.fragment != null || url.pathSegments != expectedPath
        ) return null

        val digest = SHA256.matchEntire(asset.digest.orEmpty())?.groupValues?.get(1) ?: return null
        if (asset.size <= 0 || asset.state != "uploaded") return null
        return UpdateManifest(
            versionCode = versionCode,
            versionName = versionName,
            apkUrl = url.toString(),
            sha256 = digest,
            sizeBytes = asset.size,
            publishedAt = publishedAt.orEmpty(),
            notes = body.orEmpty().lineSequence()
                .map { it.trim().trimStart('#', '-', '*').trim().take(240) }
                .filter { it.isNotEmpty() }
                .take(12)
                .toList(),
        )
    }
}

@Serializable
internal data class GitHubAsset(
    val name: String,
    @SerialName("browser_download_url") val url: String,
    val size: Long = 0,
    val state: String = "",
    val digest: String? = null,
)

/** Stable serialized format for a download already in progress. */
@Serializable
data class UpdateManifest(
    @SerialName("version_code") val versionCode: Int = 0,
    @SerialName("version_name") val versionName: String = "",
    @SerialName("apk_url") val apkUrl: String = "",
    val sha256: String = "",
    @SerialName("size_bytes") val sizeBytes: Long = 0L,
    @SerialName("published_at") val publishedAt: String = "",
    val notes: List<String> = emptyList(),
    @SerialName("min_version_code") val minVersionCode: Int = 0,
) {
    /**
     * 清单是否值得安装：版本号必须递增，且下载地址必须是 HTTPS。
     * 只认 https 是为了防止清单被篡改成明文地址后装进被替换的包。
     */
    fun isNewerThan(currentCode: Int): Boolean =
        versionCode > currentCode && apkUrl.startsWith("https://")

    /** 低于最低支持版本时不给「稍后」，只留更新。 */
    fun isForcedFor(currentCode: Int): Boolean = minVersionCode > currentCode
}

/**
 * 自动弹层策略：跳过的版本不再打扰；同一个版本一天最多弹一次。
 *
 * 手动检查不走这里（用户主动点了就要给结果），强制更新也不受「跳过」限制。
 */
fun shouldAutoPrompt(
    manifest: UpdateManifest,
    currentCode: Int,
    skippedCode: Int,
    lastPromptDay: String,
    today: String,
): Boolean {
    if (!manifest.isNewerThan(currentCode)) return false
    val forced = manifest.isForcedFor(currentCode)
    if (!forced && manifest.versionCode <= skippedCode) return false
    return lastPromptDay != today
}

/** 下载进度百分比；总量未知时保持 0，避免出现负数或超过 100。 */
fun downloadPercent(done: Long, total: Long): Int {
    if (done <= 0 || total <= 0) return 0
    return (done * 100 / total).toInt().coerceIn(0, 100)
}
