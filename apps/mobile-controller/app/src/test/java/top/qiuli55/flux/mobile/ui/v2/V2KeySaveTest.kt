package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.ApiKeyEntry
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.data.KeyProbeModel
import top.qiuli55.flux.mobile.data.KeyProbeResult

/** 保存密钥 + 保存后探测的竞态：切表单/取消后，旧 probe/error 不得写回新表单。 */
class V2KeySaveTest {

    private val fakeApi = FluxApi(ConnectionConfig())

    private fun entry(id: String) = ApiKeyEntry(id = id, name = "测试密钥 $id")

    private fun probeResult(model: String): KeyProbeResult = KeyProbeResult(
        ok = false,
        models = listOf(KeyProbeModel(model = model, ok = false, reason = "模型不可用")),
    )

    private data class Callback(
        val error: String,
        val saved: ApiKeyEntry?,
        val probe: KeyProbeResult?,
    )

    private suspend fun runSave(
        keyId: String?,
        probeGate: CompletableDeferred<KeyProbeResult>? = null,
        isCurrent: () -> Boolean,
        onResult: (Callback) -> Unit,
        create: (suspend () -> ApiKeyEntry)? = null,
    ) {
        performKeySave(
            keyId = keyId,
            api = { fakeApi },
            create = { create?.invoke() ?: entry("new") },
            update = { entry(keyId.orEmpty()) },
            onSaved = {},
            listKeys = { emptyList() },
            probe = { _, _ -> probeGate?.await() ?: KeyProbeResult(ok = true) },
            onProbePersisted = {},
            onKeys = {},
            isCurrent = isCurrent,
            readable = { it.message ?: "失败" },
            onResult = { error, saved, probe -> onResult(Callback(error, saved, probe)) },
        )
    }

    @Test
    fun `old probe success is dropped after switching to another form`() = runBlocking {
        val gate = CompletableDeferred<KeyProbeResult>()
        var current = true
        val calls = mutableListOf<Callback>()

        val job = launch(Dispatchers.Unconfined) {
            runSave(
                keyId = "a",
                probeGate = gate,
                isCurrent = { current },
                onResult = { calls += it },
            )
        }

        // 探测已挂起：模拟切到新建 / 密钥 B
        current = false
        gate.complete(probeResult("model-a"))
        job.join()

        assertTrue("过期探测不得回调 UI", calls.isEmpty())
    }

    @Test
    fun `old probe failure is dropped after switching to another form`() = runBlocking {
        val gate = CompletableDeferred<Unit>()
        var current = true
        val calls = mutableListOf<Callback>()

        val job = launch(Dispatchers.Unconfined) {
            performKeySave(
                keyId = "a",
                api = { fakeApi },
                create = { entry("a") },
                update = { entry("a") },
                onSaved = {},
                listKeys = { emptyList() },
                probe = { _, _ ->
                    gate.await()
                    throw FluxApiException("probe_failed", "探测失败")
                },
                onProbePersisted = {},
                onKeys = {},
                isCurrent = { current },
                readable = { it.message ?: "失败" },
                onResult = { error, saved, probe -> calls += Callback(error, saved, probe) },
            )
        }

        current = false
        gate.complete(Unit)
        job.join()

        assertTrue("过期探测错误不得写回新表单", calls.isEmpty())
    }

    @Test
    fun `cancellation is rethrown instead of being reported as save error`() = runBlocking {
        val gate = CompletableDeferred<KeyProbeResult>()
        val calls = mutableListOf<Callback>()

        val job = launch(Dispatchers.Unconfined) {
            runSave(
                keyId = "a",
                probeGate = gate,
                isCurrent = { true },
                onResult = { calls += it },
            )
        }
        job.cancel()
        gate.complete(probeResult("model-a"))
        job.join()

        assertTrue("取消应结束协程", job.isCancelled)
        assertTrue("取消不得触发「已保存但探测失败」回调", calls.isEmpty())
    }

    @Test
    fun `probe failure keeps saved config and reports null probe`() = runBlocking {
        val calls = mutableListOf<Callback>()

        performKeySave(
            keyId = "a",
            api = { fakeApi },
            create = { entry("a") },
            update = { entry("a") },
            onSaved = {},
            listKeys = { emptyList() },
            probe = { _, _ -> throw FluxApiException("provider_timeout", "请求超时") },
            onProbePersisted = {},
            onKeys = {},
            isCurrent = { true },
            readable = { it.message ?: "失败" },
            onResult = { error, saved, probe -> calls += Callback(error, saved, probe) },
        )

        assertEquals(1, calls.size)
        assertEquals("", calls.single().error)
        assertEquals("a", calls.single().saved?.id)
        assertEquals(null, calls.single().probe)
    }

    @Test
    fun `api resolution failure goes through the save failure callback`() = runBlocking {
        val calls = mutableListOf<Callback>()

        performKeySave(
            keyId = "a",
            api = { throw FluxApiException("config_missing", "读取配置失败") },
            create = { error("api 解析失败时不得继续创建") },
            update = { error("api 解析失败时不得继续更新") },
            onSaved = {},
            listKeys = { emptyList() },
            probe = { _, _ -> KeyProbeResult(ok = true) },
            onProbePersisted = {},
            onKeys = {},
            isCurrent = { true },
            readable = { it.message ?: "失败" },
            onResult = { error, saved, probe -> calls += Callback(error, saved, probe) },
        )

        assertEquals(1, calls.size)
        assertEquals("读取配置失败", calls.single().error)
        assertEquals(null, calls.single().saved)
        assertEquals(null, calls.single().probe)
    }

    @Test
    fun `api resolution failure is dropped when the form is already stale`() = runBlocking {
        val calls = mutableListOf<Callback>()

        performKeySave(
            keyId = "a",
            api = { throw FluxApiException("config_missing", "读取配置失败") },
            create = { error("不得继续创建") },
            update = { error("不得继续更新") },
            onSaved = {},
            listKeys = { emptyList() },
            probe = { _, _ -> KeyProbeResult(ok = true) },
            onProbePersisted = {},
            onKeys = {},
            isCurrent = { false },
            readable = { it.message ?: "失败" },
            onResult = { error, saved, probe -> calls += Callback(error, saved, probe) },
        )

        assertTrue("过期表单不得收到旧错误", calls.isEmpty())
    }

    @Test
    fun `new generation makes old callback stale even when it finishes`() = runBlocking {
        val coordinator = KeySaveCoordinator()
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val gate = CompletableDeferred<Unit>()
        val flags = mutableListOf<Boolean>()

        val first = coordinator.start(scope) { isCurrent ->
            try {
                gate.await()
            } catch (_: CancellationException) {
                // 模拟网络回调已经拿到结果，即使取消也无法打断
            }
            flags += isCurrent()
        }

        coordinator.cancel()
        gate.complete(Unit)
        first.join()

        assertEquals("代数已变则回调必须自认过期", listOf(false), flags)
    }

    @Test
    fun `starting a new save cancels the previous job`() = runBlocking {
        val coordinator = KeySaveCoordinator()
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val gate = CompletableDeferred<Unit>()

        val first = coordinator.start(scope) { gate.await() }
        val second = coordinator.start(scope) { }

        assertTrue("再次保存应取消上一轮", first.isCancelled)
        assertTrue(second.isCompleted)
    }

    @Test
    fun `cancel of an in-flight save refreshes the key list`() = runBlocking {
        val coordinator = KeySaveCoordinator()
        val scope = CoroutineScope(Dispatchers.Unconfined)
        val gate = CompletableDeferred<Unit>()
        coordinator.start(scope) { gate.await() }
        var refreshes = 0

        cancelKeySave(coordinator) { refreshes += 1 }

        assertEquals("取消在途保存后应补拉一次密钥列表", 1, refreshes)
    }

    @Test
    fun `cancel with no in-flight save does not refresh the key list`() {
        var refreshes = 0

        cancelKeySave(KeySaveCoordinator()) { refreshes += 1 }

        assertEquals(0, refreshes)
        assertFalse(KeySaveCoordinator().cancel())
    }
}
