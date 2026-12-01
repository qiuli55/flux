package top.qiuli55.flux.mobile.core.datastore

import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.emptyPreferences
import java.io.IOException
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map

/**
 * `flux_account_{hash}`（账号级）偏好封装（05 第 10.2 节）。
 *
 * 每个账号一个文件，切换账号时互不影响；退出登录时由账号清除流程删除。
 */
class AccountPreferencesStore(
    private val dataStore: DataStore<Preferences>,
    val accountHash: String,
) {

    private val preferences: Flow<Preferences> = dataStore.data.catch { error ->
        if (error is IOException) emit(emptyPreferences()) else throw error
    }

    /** 默认 `main`（主助理）。 */
    val lastAssistantId: Flow<String> = preferences.map { prefs ->
        prefs[PrefKeys.Account.LAST_ASSISTANT_ID] ?: DEFAULT_ASSISTANT_ID
    }

    /** 传 null 删除，回到默认值。 */
    suspend fun setLastAssistantId(assistantId: String?) {
        dataStore.edit { prefs ->
            if (assistantId == null) {
                prefs.remove(PrefKeys.Account.LAST_ASSISTANT_ID)
            } else {
                prefs[PrefKeys.Account.LAST_ASSISTANT_ID] = assistantId
            }
        }
    }

    companion object {
        const val DEFAULT_ASSISTANT_ID = "main"
    }
}
