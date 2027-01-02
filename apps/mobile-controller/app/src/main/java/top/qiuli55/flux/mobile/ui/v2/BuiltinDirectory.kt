package top.qiuli55.flux.mobile.ui.v2

import java.security.MessageDigest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import top.qiuli55.flux.mobile.data.BuiltinPolicy
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.BuiltinCatalogStore
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.BuiltinOffer
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.data.FluxEnv

internal const val BUILTIN_TTL_MS = 60_000L
internal const val BUILTIN_TIMEOUT_MS = 12_000L

/** Never store tokens in a key. A different device, account or runtime gets a fresh directory. */
internal data class BuiltinScope(
    val cloud: String, val owner: String, val device: String, val runtime: String, val agent: String,
) {
    val diskKey by lazy {
        val id = listOf(cloud, owner, device, runtime, agent).joinToString("") { "${it.length}:$it" }
        MessageDigest.getInstance("SHA-256").digest(id.toByteArray()).joinToString("") { "%02x".format(it) }
    }

    fun matches(account: AccountSession?) = account != null && account.isSignedIn &&
        account.username == owner && account.cloudUrl == cloud && account.deviceId == device
}

internal fun builtinScope(account: AccountSession?, agent: V2Agent?): BuiltinScope? {
    if (account == null || !account.isSignedIn || !account.hasDevice || account.username.isBlank() ||
        agent == null || !agent.supportsPersonalModels()) return null
    return BuiltinScope(account.cloudUrl, account.username, account.deviceId, agent.runtime, agent.id)
}

internal fun V2Agent.supportsPersonalModels() = id.isNotBlank() && runtime.isNotBlank() &&
    runtime !in setOf("kiro", "cursor", "cursor-agent") && sdkReady != false &&
    "normal" in permissionModes && (runtime != CREW_RUNTIME || sdkReady == true)

internal data class DirectorySnapshot(
    // 'confirmed' is ALWAYS a previous intersection, never an unfiltered runtime response.
    val confirmed: List<BuiltinOffer> = emptyList(),
    val raw: List<BuiltinOffer>? = null,
    val loading: Boolean = false,
    val error: String? = null,
    val checkedAt: Long? = null,
)

internal fun BuiltinModelStatus.allowed(offers: List<BuiltinOffer>): List<BuiltinOffer> {
    if (!isReady || hasInsufficientBalance) return emptyList()
    val entitled = models.filter { BuiltinPolicy.allows(it.id, it.displayName) }.mapTo(mutableSetOf()) { it.id }
    return offers.filter { it.model in entitled && BuiltinPolicy.allows(it) && it.offer.startsWith("na_") &&
        it.offer.length > 3 && it.version.isNotBlank() }.distinctBy { it.model }
}

private suspend fun readPersonalDirectory(scope: BuiltinScope, force: Boolean): List<BuiltinOffer> {
    val config = FluxEnv.configWithFreshToken()
    val session = FluxEnv.currentAccount()
    check(config.isRelay && scope.matches(session) && session?.proxyBaseUrl == config.baseUrl &&
        session.accessToken == config.token)
    val items = FluxEnv.api(config).personalModels(scope.runtime, force)
    check(scope.matches(FluxEnv.currentAccount()))
    return items
}

/** One owner per workspace. All mutations run on the owner's main scope, disk I/O is serialized off it. */
internal class BuiltinDirectories(
    private val owner: CoroutineScope,
    private val fetch: suspend (BuiltinScope, Boolean) -> List<BuiltinOffer> = ::readPersonalDirectory,
    private val read: suspend (String) -> List<BuiltinOffer> = { BuiltinCatalogStore.read(it) },
    private val write: suspend (String, List<BuiltinOffer>) -> Unit = { key, offers -> BuiltinCatalogStore.write(key, offers) },
    private val purge: suspend () -> Unit = { BuiltinCatalogStore.clearAll() },
    private val now: () -> Long = { android.os.SystemClock.elapsedRealtime() },
    private val io: kotlinx.coroutines.CoroutineDispatcher = Dispatchers.IO,
) {
    val entries = MutableStateFlow<Map<BuiltinScope, DirectorySnapshot>>(emptyMap())
    private val requests = mutableMapOf<BuiltinScope, Job>()
    private val disk = Mutex()
    private var generation = 0L
    private var bypassNextRead = false
    private var status: BuiltinModelStatus? = null

    fun reset(revoke: Boolean = false) {
        generation++
        bypassNextRead = revoke
        requests.values.forEach { it.cancel() }
        requests.clear()
        entries.value = emptyMap()
        status = null
        if (revoke) owner.launch { disk.withLock { withContext(io) { purge() } } }
    }

    fun reconcile(next: BuiltinModelStatus) {
        if (!next.isReady || next.hasInsufficientBalance || next.models.isEmpty()) {
            reset(revoke = true)
            status = next
            return
        }
        val removed = status?.models?.any { before -> next.models.none { it.id == before.id } } == true
        if (removed) owner.launch { disk.withLock { withContext(io) { purge() } } }
        status = next
        entries.value.forEach { (key, entry) -> publish(key, entry) }
    }

    private fun publish(key: BuiltinScope, entry: DirectorySnapshot) {
        val confirmed = status?.allowed(entry.raw ?: entry.confirmed) ?: entry.confirmed
        val previous = entries.value[key]
        entries.value = entries.value + (key to entry.copy(confirmed = confirmed))
        if (entry.raw == null || status == null ||
            (previous?.confirmed == confirmed && previous.checkedAt == entry.checkedAt && previous.raw != null)) return
        val stamp = generation
        owner.launch {
            disk.withLock {
                if (stamp == generation && entries.value[key]?.confirmed == confirmed) {
                    withContext(io) { write(key.diskKey, confirmed) }
                }
            }
        }
    }

    fun refresh(key: BuiltinScope, force: Boolean = false) {
        if (requests[key]?.isActive == true) return
        val before = entries.value[key]
        if (!force && before?.checkedAt?.let { now() - it in 0 until BUILTIN_TTL_MS } == true) return
        val stamp = generation
        val bypass = bypassNextRead
        bypassNextRead = false
        requests[key] = owner.launch {
            var old = before ?: DirectorySnapshot()
            publish(key, old.copy(loading = true, error = null))
            try {
                if (before == null && !bypass) {
                    val cached = disk.withLock { withContext(io) { read(key.diskKey) } }
                    if (generation != stamp) return@launch
                    old = old.copy(confirmed = cached.filter { BuiltinPolicy.allows(it) })
                    publish(key, old.copy(loading = true))
                }
                val items = withTimeoutOrNull(BUILTIN_TIMEOUT_MS) { fetch(key, force || bypass) }
                currentCoroutineContext().ensureActive()
                if (generation != stamp) return@launch
                if (items == null) {
                    publish(key, DirectorySnapshot(confirmed = old.confirmed, error = "模型目录读取超时，点击重试"))
                } else {
                    publish(key, DirectorySnapshot(
                        confirmed = old.confirmed.filter { cached -> cached in items },
                        raw = items, checkedAt = now(),
                    ))
                }
            } catch (cancel: CancellationException) {
                throw cancel
            } catch (failure: Exception) {
                if (generation != stamp) return@launch
                if (failure is java.io.IOException || (failure is FluxApiException && failure.code == "network_error")) {
                    publish(key, DirectorySnapshot(confirmed = old.confirmed, error = "模型目录读取超时或网络异常，点击重试"))
                } else {
                    publish(key, DirectorySnapshot(error = "模型目录读取失败，点击重试"))
                    disk.withLock { withContext(io) { write(key.diskKey, emptyList()) } }
                }
            }
        }
    }
}
