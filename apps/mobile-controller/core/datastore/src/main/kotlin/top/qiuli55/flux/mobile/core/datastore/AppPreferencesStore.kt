package top.qiuli55.flux.mobile.core.datastore

import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.emptyPreferences
import java.io.IOException
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map

data class InteractionPreferences(
    val haptics: Boolean = true,
    val reduceMotion: Boolean = false,
    val softQueueInterrupt: Boolean = false,
)

/**
 * `flux_app`（设备级）偏好封装（05 第 10.1 节）。
 *
 * 读取遇到 IO 错误时回落到空偏好，不向界面抛异常；写入用 DataStore 的原子 edit。
 */
class AppPreferencesStore(
    private val dataStore: DataStore<Preferences>,
) {

    private val preferences: Flow<Preferences> = dataStore.data.catch { error ->
        if (error is IOException) emit(emptyPreferences()) else throw error
    }

    val themeMode: Flow<ThemeMode> = preferences.map { prefs ->
        ThemeMode.fromWire(prefs[PrefKeys.App.THEME_MODE])
    }

    suspend fun setThemeMode(mode: ThemeMode) {
        dataStore.edit { prefs -> prefs[PrefKeys.App.THEME_MODE] = mode.wireValue }
    }

    val interaction: Flow<InteractionPreferences> = preferences.map { prefs ->
        InteractionPreferences(
            haptics = prefs[PrefKeys.App.HAPTICS] ?: true,
            reduceMotion = prefs[PrefKeys.App.REDUCE_MOTION] ?: false,
            softQueueInterrupt = prefs[PrefKeys.App.SOFT_QUEUE_INTERRUPT] ?: false,
        )
    }

    suspend fun setHaptics(enabled: Boolean) {
        dataStore.edit { prefs -> prefs[PrefKeys.App.HAPTICS] = enabled }
    }

    suspend fun setReduceMotion(enabled: Boolean) {
        dataStore.edit { prefs -> prefs[PrefKeys.App.REDUCE_MOTION] = enabled }
    }

    suspend fun setSoftQueueInterrupt(enabled: Boolean) {
        dataStore.edit { prefs -> prefs[PrefKeys.App.SOFT_QUEUE_INTERRUPT] = enabled }
    }

    val pasteAlwaysInline: Flow<Boolean> = preferences.map { prefs ->
        prefs[PrefKeys.App.PASTE_ALWAYS_INLINE] ?: false
    }

    suspend fun setPasteAlwaysInline(alwaysInline: Boolean) {
        dataStore.edit { prefs -> prefs[PrefKeys.App.PASTE_ALWAYS_INLINE] = alwaysInline }
    }

    /** 0 表示尚未迁移。 */
    val migrationVersion: Flow<Int> = preferences.map { prefs ->
        prefs[PrefKeys.App.MIGRATION_VERSION] ?: 0
    }

    suspend fun setMigrationVersion(version: Int) {
        dataStore.edit { prefs -> prefs[PrefKeys.App.MIGRATION_VERSION] = version }
    }
}
