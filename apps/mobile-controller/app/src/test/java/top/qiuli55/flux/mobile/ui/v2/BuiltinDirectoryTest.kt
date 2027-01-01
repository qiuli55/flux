package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.ui.graphics.Color
import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.delay
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.*
import org.junit.Test
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.BuiltinModel
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.BuiltinOffer

@OptIn(ExperimentalCoroutinesApi::class)
class BuiltinDirectoryTest {
    private val agent = V2Agent("agent", CREW_NAME, "", 0, 0, Color.Black,
        runtime = CREW_RUNTIME, permissionModes = listOf("normal"), sdkReady = true)
    private val account = AccountSession(username = "a", deviceId = "A", accessToken = "fixture")
    private val key = checkNotNull(builtinScope(account, agent))
    private val offer = BuiltinOffer("Kimi-K3.1-Pro", "na_test", "v1")
    private val other = offer.copy(model = "GLM-5.4")
    private val ready = BuiltinModelStatus(state = "ready", models = listOf(BuiltinModel(offer.model, "Model")))
    private val offers = listOf(offer, other)

    @Test
    fun scopeIncludesCloudAccountDeviceRuntimeAndAgentButNeverTokens() {
        val ids = listOf(key, key.copy(cloud = "https://other.test"), key.copy(owner = "b"),
            key.copy(device = "B"), key.copy(runtime = "dsh"), key.copy(agent = "other"))
        assertEquals(ids.size, ids.map { it.diskKey }.toSet().size)
        assertTrue(ids.all { it.diskKey.matches(Regex("[a-f0-9]{64}")) })
        assertEquals(key, builtinScope(account.copy(accessToken = "renewed"), agent))
        assertNull(builtinScope(account.copy(accessToken = ""), agent))
        assertNull(builtinScope(account.copy(deviceId = ""), agent))
        assertNull(builtinScope(account, agent.copy(sdkReady = false)))
        assertNull(builtinScope(account, agent.copy(permissionModes = listOf("plan"))))
        listOf("kiro", "cursor", "cursor-agent").forEach { assertNull(builtinScope(account, agent.copy(runtime = it))) }
        assertNotNull(builtinScope(account, agent.copy(runtime = "dsh", sdkReady = null)))
    }

    @Test
    fun diskIntersectionIsImmediateRequestsMergeAndManualRefreshBypassesTtl() = runTest {
        val external = offer.copy(model = "gpt-6.3-astra", offer = "na_old")
        val cached = mutableMapOf(key.diskKey to listOf(external, offer))
        val forces = mutableListOf<Boolean>()
        val gate = CompletableDeferred<Unit>()
        val repo = BuiltinDirectories(this, fetch = { _, force -> forces.add(force); gate.await(); offers },
            read = { cached[it].orEmpty() }, write = { id, list -> cached[id] = list }, purge = { cached.clear() },
            now = { testScheduler.currentTime }, io = StandardTestDispatcher(testScheduler))
        repo.refresh(key)
        repo.refresh(key)
        runCurrent()
        assertEquals(listOf(offer), repo.entries.value[key]?.confirmed)
        assertTrue(repo.entries.value[key]!!.loading)
        assertEquals(listOf(false), forces)
        repo.reconcile(ready)
        gate.complete(Unit)
        advanceUntilIdle()
        assertEquals(listOf(offer), cached[key.diskKey])
        assertEquals(listOf(offer), repo.entries.value[key]?.confirmed)
        repo.refresh(key)
        repo.refresh(key, true)
        runCurrent()
        assertEquals(listOf(false, true), forces)
        testScheduler.advanceTimeBy(BUILTIN_TTL_MS + 1)
        repo.refresh(key)
        advanceUntilIdle()
        assertEquals(listOf(false, true, false), forces)
        repo.reconcile(ready.copy(balanceMinor = 0L))
        advanceUntilIdle()
        assertTrue(repo.entries.value.isEmpty())
        assertTrue(cached.isEmpty())
    }

    @Test
    fun directoryAloneCannotAuthorizeAndRevocationPurgesConfirmedChoices() = runTest {
        val cached = mutableMapOf<String, List<BuiltinOffer>>()
        val repo = BuiltinDirectories(this, fetch = { _, _ -> offers }, read = { emptyList() },
            write = { id, list -> cached[id] = list }, purge = { cached.clear() },
            now = { testScheduler.currentTime }, io = StandardTestDispatcher(testScheduler))
        repo.refresh(key)
        advanceUntilIdle()
        assertTrue(repo.entries.value[key]!!.confirmed.isEmpty())
        assertTrue(cached.isEmpty())
        repo.reconcile(ready)
        advanceUntilIdle()
        assertEquals(listOf(offer), cached[key.diskKey])
        repo.reconcile(ready.copy(models = listOf(BuiltinModel(other.model, "Other"))))
        advanceUntilIdle()
        assertEquals(listOf(other), cached[key.diskKey])
        assertEquals(listOf(other), repo.entries.value[key]!!.confirmed)
        repo.reconcile(ready.copy(state = "blocked"))
        advanceUntilIdle()
        assertTrue(repo.entries.value.isEmpty())
        assertTrue(cached.isEmpty())
    }

    @Test
    fun timeoutsAndNetworkErrorsKeepConfirmedOffersButResetDropsLateResponse() = runTest {
        var attempt = 0
        val cached = mutableMapOf(key.diskKey to listOf(offer, offer.copy(model = "fast-model")))
        val repo = BuiltinDirectories(this, fetch = { _, _ ->
            if (++attempt == 2) throw IOException()
            delay(BUILTIN_TIMEOUT_MS + 100)
            offers
        }, read = { cached[it].orEmpty() }, write = { id, list -> cached[id] = list },
            purge = { cached.clear() }, now = { testScheduler.currentTime }, io = StandardTestDispatcher(testScheduler))
        repo.reconcile(ready)
        repeat(2) {
            repo.refresh(key, true)
            advanceUntilIdle()
            assertEquals(listOf(offer), repo.entries.value[key]?.confirmed)
            assertFalse(repo.entries.value[key]!!.loading)
            assertNotNull(repo.entries.value[key]?.error)
        }
        repo.refresh(key, true)
        runCurrent()
        repo.reset(revoke = true)
        advanceUntilIdle()
        assertTrue(cached.isEmpty())
        assertTrue(repo.entries.value.isEmpty())
    }

    @Test
    fun failedStatusEmptyAndDeniedRemainDistinctEvenWithSuccessDirectory() {
        val failed = builtinModelChoices(null, offers, false, "状态超时").single()
        assertTrue(failed.sourceKind.contains("重试"))
        assertNull(failed.builtin)
        assertFalse(builtinModelChoices(null, offers, false).single().sourceKind.contains("正在"))
        assertTrue(builtinModelChoices(ready, emptyList(), false).single().sourceKind.contains("目录为空"))
        assertTrue(builtinModelChoices(ready, listOf(other), false).single().sourceKind.contains("没有匹配"))
        assertEquals(offer, builtinModelChoices(null, offers, false, loading = true, confirmed = listOf(offer)).single().builtin)
        assertNull(builtinModelChoices(ready.copy(balanceMinor = 0), offers, false, confirmed = listOf(offer)).single().builtin)
        assertNull(builtinModelChoices(ready.copy(state = "disabled"), offers, false, confirmed = listOf(offer)).single().builtin)
    }

    @Test
    fun crewRequiresExplicitMatchingSourceAndNormalText() {
        val selected = V2ChatState(null, "", "", agent.id, offer.model, offer.selector, offer)
        val options = builtinModelChoices(ready, offers, false)
        assertNull(options.nativeDefault())
        assertNull(selected.selectionIssue(agent, options, false))
        assertNotNull(selected.selectionIssue(agent, options, true))
        assertNotNull(selected.copy(permissionMode = "plan").selectionIssue(agent, options, false))
        assertNotNull(selected.copy(builtin = null).selectionIssue(agent, options, false))
        assertNotNull(selected.selectionIssue(agent, builtinModelChoices(ready.copy(balanceMinor = 0), offers, false), false))
        assertNotNull(selected.selectionIssue(agent, emptyList(), false))
    }
}
