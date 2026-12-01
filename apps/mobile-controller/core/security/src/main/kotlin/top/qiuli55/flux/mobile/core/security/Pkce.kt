package top.qiuli55.flux.mobile.core.security

import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

/**
 * OAuth PKCE（RFC 7636，S256）。
 *
 * 迁自旧 `app/src/main/java/top/qiuli55/flux/mobile/data/Pkce.kt`（旧文件保留，待 :app
 * 迁移完成后删除）。本版用 `java.util.Base64`（minSdk 26 可用），保持 43 字符
 * base64url 无填充的结果不变。
 *
 * `flux://auth` 这类自定义 scheme 可能被同 scheme 的其他 App 抢注；把 verifier
 * 留在本机、只在兑换时出示，截获登录码也无法换到会话。
 */
object Pkce {
    private val base64Url = Base64.getUrlEncoder().withoutPadding()

    /** 32 字节随机数 → 43 字符 base64url（无填充），满足 43–128 长度要求。 */
    fun newVerifier(): String {
        val bytes = ByteArray(32)
        SecureRandom().nextBytes(bytes)
        return base64Url.encodeToString(bytes)
    }

    fun challenge(verifier: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
            .digest(verifier.toByteArray(Charsets.US_ASCII))
        return base64Url.encodeToString(digest)
    }
}
