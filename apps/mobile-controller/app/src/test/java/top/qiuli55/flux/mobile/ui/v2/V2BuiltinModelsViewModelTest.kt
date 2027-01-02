package top.qiuli55.flux.mobile.ui.v2

import android.os.Looper
import androidx.lifecycle.viewModelScope
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Job
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlin.coroutines.Continuation
import kotlin.coroutines.resume
import kotlin.coroutines.suspendCoroutine
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.yield
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.junit.Before
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.BuiltinModelsApi
import top.qiuli55.flux.mobile.data.CloudApiException
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.DeviceInfo
import top.qiuli55.flux.mobile.data.SettingsStore

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33])
@OptIn(ExperimentalCoroutinesApi::class)
class V2BuiltinModelsViewModelTest {
    private val dispatcher = UnconfinedTestDispatcher()
    private val fixtureJobs = mutableListOf<Job>()
    private class Gate {
        private var continuation: Continuation<Unit>? = null
        suspend fun await() = suspendCoroutine<Unit> { continuation = it }
        fun resume() {
            val pending = continuation ?: return
            continuation = null
            pending.resume(Unit)
        }
    }

    private class FakeBuiltinApi : BuiltinModelsApi {
        var gate: Gate? = null
        var status = BuiltinModelStatus(
            state = "ready",
            balanceMinor = 0,
            currency = "CNY",
            observedAt = "2026-12-22T00:00:00Z",
        )
        var failure: Exception? = null
        var failureFor: ((String) -> Exception?)? = null
        val tokens = mutableListOf<String>()
        val gates = mutableMapOf<String, Gate>()

        override suspend fun builtinModels(accessToken: String): BuiltinModelStatus {
            tokens += accessToken
            val responseGate = gates[accessToken] ?: gate
            if (responseGate != null) {
                withContext(NonCancellable) { responseGate.await() }
            }
            (failureFor?.invoke(accessToken) ?: failure)?.let { throw it }
            return status
        }
    }

    private fun signedIn(vm: V2AppViewModel, username: String) {
        val session = AccountSession(
            cloudUrl = "http://127.0.0.1:1",
            accessToken = "$username-token",
            refreshToken = "refresh",
            username = username,
            expiresAtEpochSec = System.currentTimeMillis() / 1000 + 3600,
        )
        testSession = session
        vm.onSignedIn(session)
        shadowOf(Looper.getMainLooper()).idle()
    }

    private fun viewModel(api: FakeBuiltinApi, username: String): V2AppViewModel {
        val viewModel = V2AppViewModel(
            builtinModelsApi = { api },
            startupConfig = { ConnectionConfig() },
            accountDevices = { emptyList() },
            connectDevice = { device ->
                requireNotNull(testSession).copy(deviceId = device.deviceId, accessToken = "renewed").also {
                    testSession = it
                }
            },
        )
        fixtureJobs += requireNotNull(viewModel.viewModelScope.coroutineContext[Job])
        stateForDiagnostics = viewModel.state
        // Bootstrap reads the persisted config before login. Do not let its
        // eventual LOGIN state overwrite the account selected by this fixture.
        // Advance the main looper and test scheduler in both orders. Robolectric
        // may queue the initial continuation on either queue.
        repeat(4) {
            shadowOf(Looper.getMainLooper()).idle()
            dispatcher.scheduler.advanceUntilIdle()
        }
        awaitCondition { viewModel.state.value.boot != V2Boot.LOADING }
        signedIn(viewModel, username)
        return viewModel
    }

    private fun awaitCondition(condition: () -> Boolean) {
        repeat(100) {
            if (condition()) return
            dispatcher.scheduler.advanceUntilIdle()
            shadowOf(Looper.getMainLooper()).idle()
        }
        throw AssertionError(
            "Condition not met. tokens=${apiForDiagnostics?.tokens}, " +
                "state=${stateForDiagnostics?.value}",
        )
    }

    @Before
    fun installStore() {
        Dispatchers.setMain(dispatcher)
        testSession = null
        apiForDiagnostics = null
        stateForDiagnostics = null
        FluxEnv.installSettingsForTest(SettingsStore(RuntimeEnvironment.getApplication()))
        FluxEnv.installForTest(
            read = { testSession },
            save = { _, renewed -> testSession = renewed; true },
            expire = { testSession = null },
            refresh = { session -> session.copy(accessToken = session.accessToken + "-renewed") },
            checkAccess = { },
        )
    }

    @After
    fun resetDispatcher() {
        try {
            // selectDevice also starts reads on Dispatchers.IO. Finish their cancellation
            // before replacing Main, otherwise a late continuation can break the next UI test.
            fixtureJobs.forEach { it.cancel() }
            val deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5)
            while (fixtureJobs.any { !it.isCompleted } && System.nanoTime() < deadline) {
                dispatcher.scheduler.runCurrent()
                shadowOf(Looper.getMainLooper()).idle()
                Thread.sleep(5)
            }
            assertTrue("ViewModel jobs outlived the fixture", fixtureJobs.all { it.isCompleted })
        } finally {
            Dispatchers.resetMain()
        }
    }

    companion object {
        private var testSession: AccountSession? = null
        private var apiForDiagnostics: FakeBuiltinApi? = null
        private var stateForDiagnostics: kotlinx.coroutines.flow.StateFlow<V2AppState>? = null
    }

    @Test
    fun `zero balance remains ready and late account response is discarded`() {
        val api = FakeBuiltinApi()
        apiForDiagnostics = api
        api.status = api.status.copy(balanceMinor = 100)
        val vm = viewModel(api, "first")
        stateForDiagnostics = vm.state
        apiForDiagnostics = api
        awaitCondition { vm.state.value.builtinModels != null }
        api.tokens.clear()
        api.status = api.status.copy(balanceMinor = 0)
        val firstResponse = Gate()
        api.gates["first-token"] = firstResponse
        vm.loadBuiltinModels(force = true)
        shadowOf(Looper.getMainLooper()).idle()
        awaitCondition { api.tokens.contains("first-token") }
        api.tokens.clear()
        api.tokens += "first-token"
        signedIn(vm, "second")
        awaitCondition { vm.state.value.builtinModels != null }
        val completedSecondRequests = api.tokens.count { it == "second-token" }
        assertTrue(api.tokens.containsAll(listOf("first-token", "second-token")))
        assertTrue(vm.state.value.builtinModels?.hasInsufficientBalance == true)
        firstResponse.resume()
        shadowOf(Looper.getMainLooper()).idle()

        assertEquals("second", vm.state.value.account?.username)
        assertTrue(vm.state.value.builtinModels?.isReady == true)
        assertEquals(0L, vm.state.value.builtinModels?.balanceMinor)
        assertTrue(vm.state.value.builtinModels?.hasInsufficientBalance == true)
        assertEquals(1, api.tokens.count { it == "first-token" })
        assertEquals(completedSecondRequests, api.tokens.count { it == "second-token" })
    }

    @Test
    fun `refresh reuses an active request for the same account`() {
        val api = FakeBuiltinApi()
        val vm = viewModel(api, "same")
        awaitCondition { vm.state.value.builtinModels != null }
        val response = Gate()
        api.gates["same-token"] = response
        vm.loadBuiltinModels(force = true)
        awaitCondition { api.tokens.count { it == "same-token" } == 2 }
        vm.loadBuiltinModels(force = true)
        dispatcher.scheduler.advanceUntilIdle()

        assertEquals(2, api.tokens.count { it == "same-token" })
        response.resume()
        dispatcher.scheduler.advanceUntilIdle()
    }

    @Test
    fun `expired account leaves builtin state and balance cleared`() {
        val api = FakeBuiltinApi().apply {
            failure = CloudApiException("unauthorized", "expired", 401)
        }
        FluxEnv.installForTest(
            read = { testSession },
            save = { _, renewed -> testSession = renewed; true },
            expire = { testSession = null },
            refresh = { throw CloudApiException("unauthorized", "expired", 401) },
            checkAccess = { throw CloudApiException("unauthorized", "expired", 401) },
        )
        val vm = viewModel(api, "expired")
        vm.loadBuiltinModels(force = true)
        awaitCondition { vm.state.value.boot == V2Boot.LOGIN }

        assertEquals(V2Boot.LOGIN, vm.state.value.boot)
        assertNull(vm.state.value.account)
        assertNull(vm.state.value.builtinModels)
    }

    @Test
    fun `unavailable service never becomes a zero balance`() {
        val api = FakeBuiltinApi().apply {
            failure = CloudApiException("not_found", "missing", 404)
        }
        val vm = viewModel(api, "tester")
        vm.loadBuiltinModels(force = true)
        shadowOf(Looper.getMainLooper()).idle()

        assertNull(vm.state.value.builtinModels)
        assertEquals("当前账号云尚未提供内置模型服务", vm.state.value.builtinModelsError)
    }

    @Test
    fun selectedDeviceAndTokenSurviveLatePreselectionStatus() {
        runBlocking { FluxEnv.settings.save("http://127.0.0.1:1", "") }
        val api = FakeBuiltinApi()
        val old = Gate()
        api.gates["first-token"] = old
        val vm = viewModel(api, "first")
        awaitCondition { api.tokens.contains("first-token") }
        vm.selectDevice(DeviceInfo(deviceId = "device-A", status = "online"))
        awaitCondition { vm.state.value.builtinModels != null }
        old.resume()
        dispatcher.scheduler.runCurrent()
        assertEquals("device-A", vm.state.value.account?.deviceId)
        assertEquals("renewed", vm.state.value.account?.accessToken)
        assertEquals(listOf("first-token", "renewed"), api.tokens)
        assertEquals(false, vm.state.value.builtinModelsLoading)
    }

    @Test
    fun successfulStatusIsReusedAndRefreshDoesNotEraseWhilePending() {
        val api = FakeBuiltinApi()
        val vm = viewModel(api, "same")
        awaitCondition { vm.state.value.builtinModels != null }
        vm.loadBuiltinModels()
        assertEquals(listOf("same-token"), api.tokens)
        val old = Gate()
        api.gates["same-token"] = old
        vm.loadBuiltinModels(force = true)
        dispatcher.scheduler.runCurrent()
        assertEquals(api.status, vm.state.value.builtinModels)
        old.resume()
        dispatcher.scheduler.runCurrent()
        assertEquals(false, vm.state.value.builtinModelsLoading)
        assertEquals(2, api.tokens.size)
    }

    @Test
    fun rejectedPermitRefreshesOnlyItsOwnWorkspaceAndNeverReplaysTheMessage() {
        val api = FakeBuiltinApi()
        val vm = viewModel(api, "same")
        awaitCondition { vm.state.value.builtinModels != null }
        val session = requireNotNull(testSession)
        runBlocking { FluxEnv.notifyPermitRejected(session.copy(deviceId = "other")) }
        dispatcher.scheduler.runCurrent()
        assertEquals(1, api.tokens.size)
        api.status = api.status.copy(state = "blocked")
        runBlocking { FluxEnv.notifyPermitRejected(session) }
        awaitCondition { vm.state.value.builtinModels?.state == "blocked" }
        assertEquals(2, api.tokens.size)
        assertEquals(null, vm.state.value.busyAction)
    }

    @Test
    fun transientFailuresKeepLastConfirmedStatusButExplicitDeniedClearsIt() {
        val api = FakeBuiltinApi()
        val vm = viewModel(api, "same")
        awaitCondition { vm.state.value.builtinModels != null }
        api.failure = java.net.SocketTimeoutException()
        vm.loadBuiltinModels(force = true)
        awaitCondition { vm.state.value.builtinModelsError != null }
        assertEquals(api.status, vm.state.value.builtinModels)
        assertEquals(false, vm.state.value.builtinModelsLoading)
        api.failure = CloudApiException("denied", "denied", 403)
        vm.loadBuiltinModels(force = true)
        awaitCondition { vm.state.value.builtinModels == null }
        assertEquals(false, vm.state.value.builtinModelsLoading)
    }
}
