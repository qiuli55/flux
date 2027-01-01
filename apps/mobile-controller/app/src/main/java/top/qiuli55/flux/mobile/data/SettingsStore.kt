package top.qiuli55.flux.mobile.data

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.MutablePreferences
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.emptyPreferences
import androidx.datastore.preferences.core.longPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map
import java.io.IOException
import java.nio.charset.StandardCharsets
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

private val Context.fluxSettingsStore: DataStore<Preferences> by preferencesDataStore(
    name = "flux_settings",
)

class SettingsStore(context: Context) {
    private val appContext = context.applicationContext

    /** PKCE verifier 是登录过程中的短时凭据，用同步写避免回跳时进程重建丢失。 */
    private val oauthPrefs by lazy {
        appContext.getSharedPreferences("flux_oauth", Context.MODE_PRIVATE)
    }

    private val catalogPrefs by lazy {
        appContext.getSharedPreferences("flux_builtin_catalog", Context.MODE_PRIVATE)
    }

    internal val builtinCatalog = BuiltinCatalogCache(
        load = {
            catalogPrefs.getString(CATALOG_KEY, null)?.let { raw ->
                // 拒绝旧明文路径，解码前限制 Base64 长度。AAD 避免目录密文与登录凭据互换。
                require(raw.length <= MAX_CATALOG_CIPHERTEXT && raw.startsWith(ENCRYPTED_PREFIX))
                decryptToken(raw.removePrefix(ENCRYPTED_PREFIX), CATALOG_KEY)
            }
        },
        save = { raw ->
            val editor = catalogPrefs.edit().clear()
            if (raw != null) editor.putString(CATALOG_KEY, encryptToken(raw, CATALOG_KEY))
            editor.apply()
        },
    )

    private object Keys {
        val BASE_URL = stringPreferencesKey("base_url")
        val TOKEN = stringPreferencesKey("token")
    }

    /** 账号模式（与手动连接并存）：云地址、令牌、当前选中的设备。 */
    private object AccountKeys {
        val CLOUD_URL = stringPreferencesKey("account_cloud_url")
        val ACCESS = stringPreferencesKey("account_access")
        val REFRESH = stringPreferencesKey("account_refresh")
        val USERNAME = stringPreferencesKey("account_username")
        val DISPLAY = stringPreferencesKey("account_display")
        val EMAIL = stringPreferencesKey("account_email")
        val EXPIRES = longPreferencesKey("account_expires")
        val DEVICE_ID = stringPreferencesKey("account_device_id")
        val DEVICE_NAME = stringPreferencesKey("account_device_name")
    }

    val account: Flow<AccountSession?> = appContext.fluxSettingsStore.data
        .catch { error ->
            if (error is IOException) emit(emptyPreferences()) else throw error
        }
        .map { prefs ->
            val access = decodeStoredToken(prefs[AccountKeys.ACCESS])
            if (access.isBlank()) {
                null
            } else {
                AccountSession(
                    cloudUrl = prefs[AccountKeys.CLOUD_URL] ?: AccountSession.DEFAULT_CLOUD_URL,
                    accessToken = access,
                    refreshToken = decodeStoredToken(prefs[AccountKeys.REFRESH]),
                    username = prefs[AccountKeys.USERNAME].orEmpty(),
                    displayName = prefs[AccountKeys.DISPLAY].orEmpty(),
                    email = prefs[AccountKeys.EMAIL].orEmpty(),
                    expiresAtEpochSec = prefs[AccountKeys.EXPIRES] ?: 0L,
                    deviceId = prefs[AccountKeys.DEVICE_ID].orEmpty(),
                    deviceName = prefs[AccountKeys.DEVICE_NAME].orEmpty(),
                )
            }
        }

    suspend fun saveAccount(session: AccountSession) {
        appContext.fluxSettingsStore.edit { prefs -> prefs.writeAccount(session) }
    }

    /** Persist both cloud credentials and the device bearer together. */
    suspend fun saveRenewedAccount(previous: AccountSession, session: AccountSession): Boolean {
        var saved = false
        appContext.fluxSettingsStore.edit { prefs ->
            if (!prefs.matchesAccount(previous)) return@edit
            prefs.writeAccount(session)
            if (session.hasDevice) {
                prefs[Keys.BASE_URL] = session.proxyBaseUrl
                prefs[Keys.TOKEN] = prefs[AccountKeys.ACCESS]!!
            }
            saved = true
        }
        return saved
    }

    private fun MutablePreferences.writeAccount(session: AccountSession) {
        this[AccountKeys.CLOUD_URL] = session.cloudUrl.trim()
        this[AccountKeys.ACCESS] = encryptToken(session.accessToken)
        this[AccountKeys.REFRESH] = encryptToken(session.refreshToken)
        this[AccountKeys.USERNAME] = session.username
        this[AccountKeys.DISPLAY] = session.displayName
        this[AccountKeys.EMAIL] = session.email
        this[AccountKeys.EXPIRES] = session.expiresAtEpochSec
    }

    private fun Preferences.matchesAccount(session: AccountSession): Boolean =
        (this[AccountKeys.CLOUD_URL] ?: AccountSession.DEFAULT_CLOUD_URL) == session.cloudUrl &&
            this[AccountKeys.USERNAME].orEmpty() == session.username &&
            decodeStoredToken(this[AccountKeys.ACCESS]) == session.accessToken &&
            decodeStoredToken(this[AccountKeys.REFRESH]) == session.refreshToken

    suspend fun saveAccountDevice(session: AccountSession) {
        appContext.fluxSettingsStore.edit { prefs ->
            check(session.isSignedIn && decodeStoredToken(prefs[AccountKeys.ACCESS]) == session.accessToken) {
                error("登录状态已变更，请重新选择设备")
            }
            prefs[AccountKeys.DEVICE_ID] = session.deviceId
            prefs[AccountKeys.DEVICE_NAME] = session.deviceName
            prefs[Keys.BASE_URL] = session.proxyBaseUrl
            prefs[Keys.TOKEN] = encryptToken(session.accessToken)
        }
    }

    suspend fun clearDevice() {
        appContext.fluxSettingsStore.edit { prefs ->
            prefs.remove(AccountKeys.DEVICE_ID)
            prefs.remove(AccountKeys.DEVICE_NAME)
        }
    }

    suspend fun clearAccount(expected: AccountSession? = null): Boolean {
        var cleared = false
        appContext.fluxSettingsStore.edit { prefs ->
            if (expected != null && !prefs.matchesAccount(expected)) return@edit

            listOf(
                Keys.BASE_URL,
                Keys.TOKEN,
                AccountKeys.CLOUD_URL,
                AccountKeys.ACCESS,
                AccountKeys.REFRESH,
                AccountKeys.USERNAME,
                AccountKeys.DISPLAY,
                AccountKeys.EMAIL,
                AccountKeys.EXPIRES,
                AccountKeys.DEVICE_ID,
                AccountKeys.DEVICE_NAME,
            ).forEach { prefs.remove(it) }
            cleared = true
        }
        if (cleared) builtinCatalog.clearAll()
        return cleared
    }

    val config: Flow<ConnectionConfig> = appContext.fluxSettingsStore.data
        .catch { error ->
            if (error is IOException) emit(emptyPreferences()) else throw error
        }
        .map { prefs ->
            ConnectionConfig(
                baseUrl = prefs[Keys.BASE_URL] ?: ConnectionConfig.DEFAULT_BASE_URL,
                token = decodeStoredToken(prefs[Keys.TOKEN]),
            )
        }

    suspend fun save(baseUrl: String, token: String) {
        appContext.fluxSettingsStore.edit { prefs ->
            prefs[Keys.BASE_URL] = baseUrl.trim()
            prefs[Keys.TOKEN] = encryptToken(token)
        }
    }

    fun saveOauthVerifier(verifier: String) {
        oauthPrefs.edit().putString(OAUTH_VERIFIER, verifier).commit()
    }

    fun readOauthVerifier(): String = oauthPrefs.getString(OAUTH_VERIFIER, "").orEmpty()

    fun clearOauthVerifier() {
        oauthPrefs.edit().remove(OAUTH_VERIFIER).commit()
    }

    private fun decodeStoredToken(raw: String?): String {
        if (raw.isNullOrBlank()) return ""
        if (!raw.startsWith(ENCRYPTED_PREFIX)) {
            // 兼容 v0.1.0/v0.1.1 已经保存到 DataStore 的旧明文 Token。
            // 下次保存时会自动迁移为加密格式。
            return raw
        }
        return runCatching { decryptToken(raw.removePrefix(ENCRYPTED_PREFIX)) }.getOrDefault("")
    }

    private fun encryptToken(token: String, purpose: String? = null): String {
        if (token.isBlank()) return ""
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        if (purpose != null) cipher.updateAAD(purpose.toByteArray(StandardCharsets.UTF_8))
        val iv = cipher.iv
        val ciphertext = cipher.doFinal(token.toByteArray(StandardCharsets.UTF_8))
        val packed = ByteArray(1 + iv.size + ciphertext.size)
        packed[0] = iv.size.toByte()
        System.arraycopy(iv, 0, packed, 1, iv.size)
        System.arraycopy(ciphertext, 0, packed, 1 + iv.size, ciphertext.size)
        return ENCRYPTED_PREFIX + Base64.encodeToString(packed, Base64.NO_WRAP)
    }

    private fun decryptToken(encoded: String, purpose: String? = null): String {
        val packed = Base64.decode(encoded, Base64.NO_WRAP)
        require(packed.isNotEmpty())
        val ivLength = packed[0].toInt() and 0xFF
        require(ivLength in 12..16 && packed.size > ivLength + 1)
        val iv = packed.copyOfRange(1, 1 + ivLength)
        val ciphertext = packed.copyOfRange(1 + ivLength, packed.size)
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(
            Cipher.DECRYPT_MODE,
            getOrCreateKey(),
            GCMParameterSpec(128, iv),
        )
        if (purpose != null) cipher.updateAAD(purpose.toByteArray(StandardCharsets.UTF_8))
        return String(cipher.doFinal(ciphertext), StandardCharsets.UTF_8)
    }

    private fun getOrCreateKey(): SecretKey {
        val keyStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        val existing = keyStore.getKey(KEY_ALIAS, null)
        if (existing != null) {
            return existing as SecretKey
        }

        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        val generated = generator.generateKey()
        return generated
    }

    companion object {
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val KEY_ALIAS = "flux.mobile.token"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val ENCRYPTED_PREFIX = "v1:"
        private const val CATALOG_KEY = "builtin_catalog_v1"
        private const val MAX_CATALOG_CIPHERTEXT = 128 * 1024 * 4 + 128
        private const val OAUTH_VERIFIER = "pkce_verifier"
    }
}
