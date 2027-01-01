package top.qiuli55.flux.mobile.data

import android.content.Context
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

object FluxEnv {
    lateinit var settings: SettingsStore
        private set

    private val refreshMutex = Mutex()
    private val _accountExpired = MutableSharedFlow<Pair<String, String>>(extraBufferCapacity = 1)
    internal val accountExpired = _accountExpired.asSharedFlow()

    // Notify only the affected workspace. No session tokens or grants in the replay buffer.
    private val _permitRejected = MutableSharedFlow<Triple<String, String, String>>(extraBufferCapacity = 1)
    internal val permitRejected = _permitRejected.asSharedFlow()

    internal suspend fun notifyPermitRejected(session: AccountSession) {
        _permitRejected.emit(Triple(session.cloudUrl, session.username, session.deviceId))
    }

    private var accountSessions = AccountSessions(
        mutex = refreshMutex,
        read = { settings.account.first() },
        save = { previous, renewed -> settings.saveRenewedAccount(previous, renewed) },
        expire = { session ->
            if (settings.clearAccount(session)) _accountExpired.emit(session.cloudUrl to session.username)
        },
        refresh = { session -> CloudApi(session.cloudUrl).refresh(session.refreshToken) },
        checkAccess = { session -> CloudApi(session.cloudUrl).checkAccess(session.accessToken) },
    )

    @androidx.annotation.VisibleForTesting
    fun installForTest(
        read: suspend () -> AccountSession?,
        save: suspend (AccountSession, AccountSession) -> Boolean,
        expire: suspend (AccountSession) -> Unit,
        refresh: suspend (AccountSession) -> AccountSession,
        checkAccess: suspend (AccountSession) -> Unit,
    ) {
        accountSessions = AccountSessions(refreshMutex, read, save, expire, refresh, checkAccess)
    }

    private val apiLock = Any()
    private var cachedApi: FluxApi? = null
    private var cachedConfig: ConnectionConfig? = null

    fun install(context: Context) {
        if (!::settings.isInitialized) {
            settings = SettingsStore(context.applicationContext)
        }
    }

    @androidx.annotation.VisibleForTesting
    fun installSettingsForTest(store: SettingsStore) {
        settings = store
    }

    /**
     * 按连接配置复用 [FluxApi]。
     *
     * 每个 FluxApi 自带一个 OkHttpClient（连接池 + 线程池 + TLS 会话缓存）；之前每次
     * `api()` 都新建一个，3 秒轮询和每次页面操作都要重新握手，既慢又费电。
     * 配置（地址 / 令牌）变化时才重建，保证改设置后下一次请求立即生效。
     */
    fun api(config: ConnectionConfig): FluxApi = synchronized(apiLock) {
        val current = cachedApi
        if (current != null && cachedConfig == config) return@synchronized current
        val renew = if (config.isRelay) ::renewDeviceAccess else null
        FluxApi(config, renew).also {
            cachedApi = it
            cachedConfig = config
        }
    }

    /** 先通过账号云确认这台设备的 Flux 后端可达，再一次写入选中设备与连接配置。 */
    suspend fun connectAccountDevice(device: DeviceInfo): AccountSession {
        val active = currentAccount() ?: throw AccountSessionExpired()
        return refreshMutex.withLock {
            val session = settings.account.first()
                ?.takeIf { it.cloudUrl == active.cloudUrl && it.username == active.username }
                ?: throw AccountSessionExpired()
            val selected = session.copy(deviceId = device.deviceId, deviceName = device.name)
            require(selected.hasDevice) { "设备标识为空，请刷新设备列表" }
            // This health check runs under the renewal lock and cannot trigger another renewal.
            val health = FluxApi(ConnectionConfig(selected.proxyBaseUrl, selected.accessToken)).health()
            check(health.status == "ok") { "设备上的 Flux 后端尚未就绪" }
            settings.saveAccountDevice(selected)
            selected
        }
    }

    suspend fun signOut(): Boolean = accountSessions.signOut(
        clearLocal = { current ->
            check(settings.clearAccount(current))
            synchronized(apiLock) {
                cachedApi = null
                cachedConfig = null
            }
        },
        revoke = { session -> CloudApi(session.cloudUrl).logout(session.refreshToken) },
    )

    suspend fun currentAccount(): AccountSession? = accountSessions.current()

    suspend fun <T> withAccount(call: suspend (AccountSession) -> T): T = accountSessions.authorized(call)

    suspend fun configWithFreshToken(): ConnectionConfig {
        val config = settings.config.first()
        if (!config.isRelay) return config
        val active = accountSessions.current()
        if (active?.hasDevice == true) return ConnectionConfig(active.proxyBaseUrl, active.accessToken)
        return settings.config.first()
    }

    private suspend fun renewDeviceAccess(config: ConnectionConfig): String? {
        val saved = settings.account.first()
            ?.takeIf { it.hasDevice && it.proxyBaseUrl == config.baseUrl }
            ?: return null
        val renewed = accountSessions.current(rejectedToken = config.token)
            ?.takeIf { it.cloudUrl == saved.cloudUrl && it.username == saved.username && it.deviceId == saved.deviceId }
            ?: return null
        return renewed.accessToken
    }
}
