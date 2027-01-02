package top.qiuli55.flux.mobile.core.datastore

import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.emptyPreferences
import java.io.IOException
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.first
import top.qiuli55.flux.mobile.core.security.TokenStorage

/**
 * `flux_session`（账号会话）偏好封装。
 *
 * 只存一条由 `:core:security` 的 `EncryptedTokenStore` 加密后的不透明字符串；
 * 本类不接触令牌明文。
 */
class SessionPreferencesStore(
    private val dataStore: DataStore<Preferences>,
) : TokenStorage {

    override suspend fun read(): String? {
        val prefs = dataStore.data.catch { error ->
            if (error is IOException) emit(emptyPreferences()) else throw error
        }.first()
        return prefs[PrefKeys.Session.AUTH_TOKENS]
    }

    override suspend fun write(value: String?) {
        dataStore.edit { prefs ->
            if (value == null) {
                prefs.remove(PrefKeys.Session.AUTH_TOKENS)
            } else {
                prefs[PrefKeys.Session.AUTH_TOKENS] = value
            }
        }
    }
}
