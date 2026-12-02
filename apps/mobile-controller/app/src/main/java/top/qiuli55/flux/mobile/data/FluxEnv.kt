package top.qiuli55.flux.mobile.data

import android.content.Context
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

object FluxEnv {
    lateinit var settings: SettingsStore
        private set

    private val refreshMutex = Mutex()

    private val apiLock = Any()
    private var cachedApi: FluxApi? = null
    private var cachedConfig: ConnectionConfig? = null

    fun install(context: Context) {
        if (!::settings.isInitialized) {
            settings = SettingsStore(context.applicationContext)
        }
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
        FluxApi(config).also {
            cachedApi = it
            cachedConfig = config
        }
    }

    /** 先通过账号云确认这台设备的 Flux 后端可达，再一次写入选中设备与连接配置。 */
    suspend fun connectAccountDevice(device: DeviceInfo): AccountSession = refreshMutex.withLock {
        val session = settings.account.first()
            ?: error("请先登录 Flux 账号")
        val selected = session.copy(deviceId = device.deviceId, deviceName = device.name)
        require(selected.hasDevice) { "设备标识为空，请刷新设备列表" }
        val health = api(ConnectionConfig(selected.proxyBaseUrl, selected.accessToken)).health()
        check(health.status == "ok") { "设备上的 Flux 后端尚未就绪" }
        settings.saveAccountDevice(selected)
        selected
    }

    suspend fun signOut() = refreshMutex.withLock {
        settings.clearAccount()
        synchronized(apiLock) {
            cachedApi = null
            cachedConfig = null
        }
    }

    /** 账号模式：baseUrl 指向云端设备中转（AccountSession.proxyBaseUrl）。 */
    private fun ConnectionConfig.isAccountMode(): Boolean = isRelay

    /**
     * 读取连接配置；账号模式下 access token 只有 30 分钟，已过期/即将过期时先续期。
     *
     * 之前只在启动时续期一次，长时间停留在应用里（如测试终端闭环）就会整页 401；
     * 每次取配置都检查一次，让任何一次页面操作都能自愈。
     */
    suspend fun configWithFreshToken(): ConnectionConfig {
        val config = settings.config.first()
        if (config.isAccountMode()) refreshAccountIfNeeded()
        return settings.config.first()
    }

    /** 续期账号令牌并写回（账号 + 当前连接）。无 refresh token 或失败返回 null。 */
    suspend fun refreshAccountIfNeeded(force: Boolean = false): AccountSession? = refreshMutex.withLock {
        val session = settings.account.first() ?: return@withLock null
        if (!session.isSignedIn || session.refreshToken.isBlank()) return@withLock null
        // expiresAtEpochSec = 0 表示旧版本没存有效期：不做主动续期，避免每次请求都打账号云。
        if (!force && (session.expiresAtEpochSec <= 0 || !session.isExpiringSoon)) return@withLock session
        val fresh = runCatching { CloudApi(session.cloudUrl).refresh(session.refreshToken) }.getOrNull()
            ?: return@withLock null
        val merged = fresh.copy(deviceId = session.deviceId, deviceName = session.deviceName)
        settings.saveAccount(merged)
        if (merged.hasDevice) settings.save(merged.proxyBaseUrl, merged.accessToken)
        merged
    }
}
