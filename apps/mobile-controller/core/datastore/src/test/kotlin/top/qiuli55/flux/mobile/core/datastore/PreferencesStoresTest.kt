package top.qiuli55.flux.mobile.core.datastore

import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.PreferenceDataStoreFactory
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import java.io.File
import java.nio.file.Files
import java.util.Base64
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

// The Android DataStore implementation selects its file replacement API by SDK level.
// Use a real supported Android SDK value on both Windows and Linux test hosts.
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33], manifest = Config.NONE)
class PreferencesStoresTest {

    private lateinit var dir: File
    private lateinit var scope: CoroutineScope

    @Before
    fun setUp() {
        dir = Files.createTempDirectory("flux-datastore").toFile()
        scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    }

    @After
    fun tearDown() {
        runBlocking { scope.coroutineContext[Job]!!.cancelAndJoin() }
        dir.deleteRecursively()
    }

    private fun dataStore(name: String): DataStore<Preferences> =
        PreferenceDataStoreFactory.create(
            scope = scope,
            produceFile = { File(dir, "$name.preferences_pb") },
        )

    @Test
    fun legacyPreferencesSurviveReplacementAndReopen() = runBlocking {
        // Fixture written with PreferenceDataStoreFactory 1.0.0. Keep unknown keys as well.
        val legacy = "ChQKCnRoZW1lLm1vZGUSBioEZGFyawomCiBpbnRlcmFjdGlvbi5zb2Z0X3F1ZXVl" +
            "X2ludGVycnVwdBICCAEKGQoPZnV0dXJlLnNlbnRpbmVsEgYqBGtlZXA="
        File(dir, "legacy.preferences_pb").writeBytes(Base64.getDecoder().decode(legacy))
        val original = AppPreferencesStore(dataStore("legacy"))
        assertEquals(ThemeMode.DARK, original.themeMode.first())
        assertTrue(original.interaction.first().softQueueInterrupt)
        original.setThemeMode(ThemeMode.LIGHT)
        original.setSoftQueueInterrupt(false)

        scope.coroutineContext[Job]!!.cancelAndJoin()
        scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        val disk = dataStore("legacy")
        val reopened = AppPreferencesStore(disk)
        assertEquals(ThemeMode.LIGHT, reopened.themeMode.first())
        assertFalse(reopened.interaction.first().softQueueInterrupt)
        assertEquals("keep", disk.data.first()[stringPreferencesKey("future.sentinel")])
    }

    @Test
    fun `主题默认 system 且可切换`() = runBlocking {
        val store = AppPreferencesStore(dataStore(FluxDataStores.FILE_APP))

        assertEquals(ThemeMode.SYSTEM, store.themeMode.first())

        store.setThemeMode(ThemeMode.DARK)
        assertEquals(ThemeMode.DARK, store.themeMode.first())
    }

    @Test
    fun `未知主题值回落到 system`() = runBlocking {
        val dataStore = dataStore(FluxDataStores.FILE_APP)
        dataStore.edit { prefs ->
            prefs[stringPreferencesKey("theme.mode")] = "sepia"
        }
        val store = AppPreferencesStore(dataStore)

        assertEquals(ThemeMode.SYSTEM, store.themeMode.first())
    }

    @Test
    fun `粘贴偏好默认 false`() = runBlocking {
        val store = AppPreferencesStore(dataStore(FluxDataStores.FILE_APP))

        assertFalse(store.pasteAlwaysInline.first())
        store.setPasteAlwaysInline(true)
        assertTrue(store.pasteAlwaysInline.first())
    }

    @Test
    fun `迁移版本默认 0`() = runBlocking {
        val store = AppPreferencesStore(dataStore(FluxDataStores.FILE_APP))

        assertEquals(0, store.migrationVersion.first())
        store.setMigrationVersion(1)
        assertEquals(1, store.migrationVersion.first())
    }

    @Test
    fun `会话令牌以不透明字符串存取`() = runBlocking {
        val store = SessionPreferencesStore(dataStore(FluxDataStores.FILE_SESSION))

        assertNull(store.read())
        store.write("v1:encrypted")
        assertEquals("v1:encrypted", store.read())
        store.write(null)
        assertNull(store.read())
    }

    @Test
    fun `账号助理默认 main 且清空后回到默认`() = runBlocking {
        val store = AccountPreferencesStore(
            dataStore(FluxDataStores.accountFileName("abc123")),
            accountHash = "abc123",
        )

        assertEquals("main", store.lastAssistantId.first())

        store.setLastAssistantId("pa-1")
        assertEquals("pa-1", store.lastAssistantId.first())

        store.setLastAssistantId(null)
        assertEquals("main", store.lastAssistantId.first())
    }

    @Test
    fun `账号文件名包含哈希`() {
        assertEquals("flux_account_deadbeef", FluxDataStores.accountFileName("deadbeef"))
    }
}
