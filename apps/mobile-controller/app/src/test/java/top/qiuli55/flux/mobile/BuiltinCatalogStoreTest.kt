package top.qiuli55.flux.mobile

import android.content.Context
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.BuiltinCatalogCache
import top.qiuli55.flux.mobile.data.BuiltinCatalogStore
import top.qiuli55.flux.mobile.data.BuiltinOffer
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.SettingsStore

class BuiltinCatalogStoreTest {
    private var now = 1_800_000_000_000L
    private var snapshot: String? = null
    private val a = "a".repeat(64)
    private val b = "b".repeat(64)
    private val offer = BuiltinOffer("model-1", "na_model", "2026-12", "可选模型")
    private fun instance() = BuiltinCatalogCache({ snapshot }, { snapshot = it }, { now })
    private val cache = instance()

    @Test
    fun persistedSnapshotContainsOnlyScopeTimeAndPublicOfferFields() {
        cache.write(a, listOf(offer))
        val entry = Json.parseToJsonElement(checkNotNull(snapshot)).jsonArray.single().jsonObject
        assertEquals(setOf("scope", "savedAt", "offers"), entry.keys)
        assertEquals(
            setOf("model_id", "offer_id", "price_version", "display_name"),
            entry.getValue("offers").jsonArray.single().jsonObject.keys,
        )
        assertEquals(listOf(offer), instance().read(a))
    }

    @Test
    fun scopeReplacementRemovalAndGlobalClearSurviveRecreation() {
        cache.write(a, listOf(offer))
        assertTrue(cache.read(b).isEmpty())
        cache.write(b, listOf(offer))
        val repriced = offer.copy(version = "2027-01")
        cache.write(a, listOf(repriced))
        assertEquals(listOf(repriced), instance().read(a))
        cache.write(a, emptyList())
        assertTrue(instance().read(a).isEmpty())
        assertEquals(listOf(offer), instance().read(b))
        cache.clearAll()
        assertNull(snapshot)
        assertTrue(instance().read(b).isEmpty())
    }

    @Test
    fun readsNeverExtendEachScopesLifetimeAndClockRollbackInvalidatesIt() {
        cache.write(a, listOf(offer))
        now += 86_399_999L
        assertEquals(listOf(offer), cache.read(a))
        cache.write(b, listOf(offer))
        now++
        assertTrue(cache.read(a).isEmpty())
        assertEquals(listOf(offer), cache.read(b))
        now -= 2
        assertTrue(instance().read(b).isEmpty())
        assertNull(snapshot)
    }

    @Test
    fun invalidOrOversizedRefreshCannotRevivePaidSelection() {
        cache.write("alice@example.org", listOf(offer))
        assertNull(snapshot)
        for (invalid in listOf(
            listOf(offer.copy(model = "")),
            listOf(offer.copy(offer = "mock")),
            listOf(offer.copy(version = " ")),
            listOf(offer.copy(label = "x".repeat(257))),
            listOf(offer, offer.copy(version = "other")),
            List(129) { offer.copy(model = "model-$it") },
        )) {
            cache.write(a, listOf(offer))
            cache.write(a, invalid)
            assertTrue(instance().read(a).isEmpty())
        }
    }

    @Test
    fun snapshotEvictsOldestScopesAndBoundsTotalSize() {
        fun scope(i: Int) = i.toString(16).padStart(64, '0')
        repeat(13) { cache.write(scope(it), listOf(offer)) }
        assertTrue(cache.read(scope(0)).isEmpty())
        assertEquals(listOf(offer), cache.read(scope(1)))
        val large = List(128) { offer.copy(model = "model-$it", label = "a".repeat(256)) }
        repeat(4) { cache.write(scope(it), large) }
        assertTrue(checkNotNull(snapshot).length <= 128 * 1024)
        assertEquals(large, instance().read(scope(3)))
        assertTrue(cache.read(scope(0)).isEmpty())
    }

    @Test
    fun corruptSnapshotAndUnavailableKeystoreDegradeToAnEmptyDirectory() {
        snapshot = "{broken"
        assertTrue(cache.read(a).isEmpty())
        assertNull(snapshot)
        val unavailable = BuiltinCatalogCache({ error("locked") }, { error("write failed") })
        unavailable.write(a, listOf(offer))
        assertTrue(unavailable.read(a).isEmpty())
        unavailable.clearAll()
    }
}

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33])
class BuiltinCatalogStoreIntegrationTest {
    @Test
    fun noPlaintextFallbackAndOnlyMatchingSignOutClearsPrivateStorage() = runBlocking {
        val context = RuntimeEnvironment.getApplication()
        val settings = SettingsStore(context)
        FluxEnv.installSettingsForTest(settings)
        val prefs = context.getSharedPreferences("flux_builtin_catalog", Context.MODE_PRIVATE)
        val scope = "a".repeat(64)
        var plaintext: String? = null
        BuiltinCatalogCache({ null }, { plaintext = it }).write(
            scope, listOf(BuiltinOffer("model", "na_test", "v1")),
        )
        prefs.edit().putString("builtin_catalog_v1", checkNotNull(plaintext)).apply()
        assertTrue(BuiltinCatalogStore.read(scope).isEmpty())
        assertTrue(prefs.all.isEmpty())

        prefs.edit().putString("builtin_catalog_v1", "old-snapshot").apply()
        assertFalse(settings.clearAccount(AccountSession(username = "stale-account")))
        assertTrue(prefs.contains("builtin_catalog_v1"))
        FluxEnv.signOut()
        assertTrue(prefs.all.isEmpty())
    }
}
