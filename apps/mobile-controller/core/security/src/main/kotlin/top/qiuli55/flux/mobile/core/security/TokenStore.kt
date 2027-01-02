package top.qiuli55.flux.mobile.core.security

import java.time.Instant
import java.util.Base64

/** 账号云令牌快照。令牌本身不进领域模型（05 第 5.3 节）。 */
data class StoredTokens(
    val accessToken: String,
    val refreshToken: String?,
    val accessTokenExpiresAt: Instant?,
)

/**
 * 令牌存取接口。
 *
 * 网络层只通过本接口读取 access token；实现负责加密与解密失败处理。
 */
interface TokenStore {
    /** 没有令牌或密文无法解开时返回 null（按「未登录」处理）。 */
    suspend fun read(): StoredTokens?

    suspend fun save(tokens: StoredTokens)

    suspend fun clear()
}

/**
 * 持久化后端（例如 `flux_session` DataStore）。
 *
 * 只存一条不透明字符串；加密由 [EncryptedTokenStore] 负责。
 */
interface TokenStorage {
    suspend fun read(): String?

    /** null 表示删除。 */
    suspend fun write(value: String?)
}

/**
 * 用 [CipherBox]（生产为 `flux.session.v1` Keystore 密钥）加密令牌后写入 [storage]。
 *
 * 解密失败按 05 第 5.3 节处理：删除 Keystore 密钥与密文，返回 null，调用方按未登录处理。
 */
class EncryptedTokenStore(
    private val cipherBox: CipherBox,
    private val storage: TokenStorage,
) : TokenStore {

    override suspend fun read(): StoredTokens? {
        val encrypted = storage.read() ?: return null
        val plaintext = try {
            cipherBox.decrypt(encrypted)
        } catch (error: SecretCipherException) {
            cipherBox.deleteKey()
            storage.write(null)
            return null
        }
        return decode(plaintext) ?: run {
            // 能解密但内容不可解析：同样视为损坏，清掉密文。
            storage.write(null)
            null
        }
    }

    override suspend fun save(tokens: StoredTokens) {
        storage.write(cipherBox.encrypt(encode(tokens)))
    }

    override suspend fun clear() {
        storage.write(null)
    }

    private fun encode(tokens: StoredTokens): ByteArray {
        val encoder = Base64.getUrlEncoder().withoutPadding()
        val access = encoder.encodeToString(tokens.accessToken.toByteArray(Charsets.UTF_8))
        val refresh = tokens.refreshToken
            ?.let { encoder.encodeToString(it.toByteArray(Charsets.UTF_8)) }
            .orEmpty()
        val expires = tokens.accessTokenExpiresAt?.epochSecond?.toString().orEmpty()
        return "$access\n$refresh\n$expires".toByteArray(Charsets.UTF_8)
    }

    private fun decode(plaintext: ByteArray): StoredTokens? {
        val parts = String(plaintext, Charsets.UTF_8).split('\n', limit = 3)
        if (parts.size != 3) return null
        val decoder = Base64.getUrlDecoder()
        val access = runCatching {
            String(decoder.decode(parts[0]), Charsets.UTF_8)
        }.getOrNull().orEmpty()
        if (access.isBlank()) return null
        val refresh = parts[1].takeIf { it.isNotEmpty() }?.let { encoded ->
            runCatching { String(decoder.decode(encoded), Charsets.UTF_8) }.getOrNull()
        }
        val expires = parts[2].toLongOrNull()?.let(Instant::ofEpochSecond)
        return StoredTokens(accessToken = access, refreshToken = refresh, accessTokenExpiresAt = expires)
    }

    companion object {
        /**
         * 生产组合：Keystore 密钥 `flux.session.v1` + 会话持久化。
         *
         * `:app` 的 DI 用 `FluxDataStores.session(context)` 作为 [storage]。
         */
        fun usingKeystore(storage: TokenStorage): TokenStore =
            EncryptedTokenStore(KeystoreCipherBox(KeystoreCipherBox.ALIAS_SESSION), storage)
    }
}
