package top.qiuli55.flux.mobile.ui.v2

import android.content.ContentResolver
import android.net.Uri
import android.util.Log
import androidx.lifecycle.ViewModelStore
import androidx.lifecycle.ViewModelStoreOwner
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import top.qiuli55.flux.mobile.data.SubscriptionProfile
import top.qiuli55.flux.mobile.data.SubscriptionRuntime
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.AccountSessionExpired
import top.qiuli55.flux.mobile.data.SESSION_EXPIRED_MESSAGE
import top.qiuli55.flux.mobile.data.Agent
import top.qiuli55.flux.mobile.data.ApiKeyEntry
import top.qiuli55.flux.mobile.data.BillingOverview
import top.qiuli55.flux.mobile.data.BillingPrices
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.BuiltinModelsApi
import top.qiuli55.flux.mobile.data.billingSyncFailure
import top.qiuli55.flux.mobile.data.ClaudeAccountStatus
import top.qiuli55.flux.mobile.data.ClaudeLoginSession
import top.qiuli55.flux.mobile.data.CloudApi
import top.qiuli55.flux.mobile.data.CloudApiException
import top.qiuli55.flux.mobile.data.CodexAccountStatus
import top.qiuli55.flux.mobile.data.CodexLoginSession
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.DeviceInfo
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.GitHubAccountStatus
import top.qiuli55.flux.mobile.data.GitHubRepo
import top.qiuli55.flux.mobile.data.KeyProbeResult
import top.qiuli55.flux.mobile.data.McpConnector
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.Artifact
import top.qiuli55.flux.mobile.data.UploadedAttachment
import top.qiuli55.flux.mobile.data.UserMemoryEntry
import top.qiuli55.flux.mobile.ui.FluxViewModel
import top.qiuli55.flux.mobile.ui.tasks.readPickedAttachment
import java.io.ByteArrayInputStream
import java.text.SimpleDateFormat
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/** 启动分流：读本地会话决定落在哪一屏。 */
enum class V2Boot { LOADING, LOGIN, DEVICES, READY }

data class V2AppState(
    val boot: V2Boot = V2Boot.LOADING,
    val account: AccountSession? = null,
    val builtinModels: BuiltinModelStatus? = null,
    val builtinModelsLoading: Boolean = false,
    val builtinModelsError: String? = null,
    val devices: List<DeviceInfo> = emptyList(),
    val tasks: List<Task> = emptyList(),
    val agents: List<V2Agent> = emptyList(),
    val models: List<String> = emptyList(),
    val deviceLabel: String = "本机",
    val refreshing: Boolean = false,
    val conversationsLoaded: Boolean = false,
    val conversationsError: String? = null,
    val loadingDevices: Boolean = false,
    val busyAction: String? = null,
    val error: String? = null,
    val notice: String? = null,
    val bootError: String? = null,
    val hideFinished: Boolean = false,
    /** 密钥库（/keys）；只在打开密钥库面板时加载。 */
    val keys: List<ApiKeyEntry> = emptyList(),
    val keysLoading: Boolean = false,
    /** 账号级用户记忆；只在打开「用户记忆」面板时加载。 */
    val memories: List<UserMemoryEntry> = emptyList(),
    val memoriesLoading: Boolean = false,
    val memorySaving: Boolean = false,
    val memoryAutoCapture: Boolean = true,
    val memoryCloudReady: Boolean = false,
    val memoryCloudError: String = "",
    val subscriptionProfiles: Map<SubscriptionRuntime, List<SubscriptionProfile>> = emptyMap(),
    val codexProfileId: String? = null,
    val claudeProfileId: String? = null,
    /** ChatGPT 账号（Codex 订阅通道）；设置页打开时加载。 */
    val codexAccount: CodexAccountStatus? = null,
    val codexLogin: CodexLoginSession? = null,
    val codexLoading: Boolean = false,
    /** Claude Code 订阅（claude.ai）；统一订阅入口打开时加载。 */
    val claudeAccount: ClaudeAccountStatus? = null,
    val claudeLogin: ClaudeLoginSession? = null,
    val claudeLoading: Boolean = false,
    /** GitHub 账号（连接器页）；进入连接器页时加载。 */
    val githubAccount: GitHubAccountStatus? = null,
    /** 授权码登录拿到的 GitHub 授权页地址；根容器用内置浏览器打开后清空。 */
    val githubAuthorizeUrl: String? = null,
    val githubLoading: Boolean = false,
    val githubRepos: List<GitHubRepo> = emptyList(),
    val githubReposLoading: Boolean = false,
    /** 连接器设置页：内置目录 + 自定义 MCP 服务器。 */
    val connectors: List<McpConnector> = emptyList(),
    val connectorsLoading: Boolean = false,
    val connectorsError: String? = null,
    /** 套餐额度（成本中心）；进首页时加载，失败不影响任务主流程。 */
    val billing: BillingOverview? = null,
    /** 官方 API 价目表；与额度一起加载，失败只是不展示。 */
    val billingPrices: BillingPrices? = null,
    val billingLoading: Boolean = false,
    val billingError: String? = null,
) {
    /** 助理自己的对话单独在助理页展示，不挤占首页的对话列表与统计。 */
    private val chatTasks: List<Task> get() = tasks.filterNot { it.origin == "assistant" }

    val conversations: List<V2Conversation>
        get() = chatTasks.map { it.toV2Conversation(deviceLabel) }
    val queueTasks: List<V2Task>
        get() = chatTasks
            .filterNot { hideFinished && it.isFinished }
            .map { it.toV2Task() }
            // 稳定分区：执行中永远在最前，其次等待，其余保持后端原序。
            // sortedBy 是稳定排序，同级顺序不会每 3 秒轮询乱跳。
            .sortedBy { it.status.queueRank }
    val decisions: List<V2Decision> get() = chatTasks.mapNotNull { it.toV2Decision() }
    val pendingCount: Int get() = chatTasks.count { it.pendingDecision != null }
    val runningCount: Int
        get() = chatTasks.count { it.status.toV2TaskStatus() == V2TaskStatus.RUNNING }
    val finishedCount: Int get() = chatTasks.count { it.isFinished }
}

class V2AppViewModel(
    private val builtinModelsApi: (String) -> BuiltinModelsApi = ::CloudApi,
    private val startupConfig: suspend () -> ConnectionConfig = { FluxEnv.settings.config.first() },
    private val accountDevices: suspend (AccountSession) -> List<DeviceInfo> = { session ->
        CloudApi(session.cloudUrl).devices(session.accessToken)
    },
) : FluxViewModel() {

    private var bootJob: Job? = null
    private var devicesJob: Job? = null
    private var refreshJob: Job? = null
    private var pollingJob: Job? = null
    private var codexLoginJob: Job? = null
    private var claudeLoginJob: Job? = null
    private var connectorsJob: Job? = null
    private var billingJob: Job? = null
    private var accountSecurityJob: Job? = null
    private var builtinModelsJob: Job? = null
    private var builtinModelsGeneration = 0L
    private var accountGeneration = 0L
    private var foreground = true

    var workspaceViewModels: ViewModelStoreOwner = newWorkspaceViewModels()
        private set

    private fun newWorkspaceViewModels() = object : ViewModelStoreOwner {
        override val viewModelStore = ViewModelStore()
    }

    private val _state = MutableStateFlow(V2AppState())
    val state = _state.asStateFlow()

    private val accountExpiryJob = viewModelScope.launch {
        FluxEnv.accountExpired.collect { (cloudUrl, username) ->
            val account = _state.value.account
            if (account?.cloudUrl == cloudUrl && account.username == username) {
                leaveWorkspace()
                _state.value = V2AppState(boot = V2Boot.LOGIN, bootError = SESSION_EXPIRED_MESSAGE)
            }
        }
    }

    init {
        bootstrap()
    }

    // ------------------------------------------------------------ 启动

    fun bootstrap() {
        if (bootJob?.isActive == true) return
        bootJob = viewModelScope.launch {
            _state.value = _state.value.copy(boot = V2Boot.LOADING, bootError = null)
            try {
                val session = FluxEnv.currentAccount()
                val config = startupConfig()
                val boot = when {
                    session?.hasDevice == true -> V2Boot.READY
                    session != null -> V2Boot.DEVICES
                    config.isComplete -> V2Boot.READY
                    else -> V2Boot.LOGIN
                }
                _state.value = _state.value.copy(
                    boot = boot,
                    account = session,
                    deviceLabel = session?.deviceName?.takeIf { it.isNotBlank() }
                        ?: hostLabel(config.baseUrl),
                )
                when (boot) {
                    V2Boot.DEVICES -> loadDevices()
                    V2Boot.READY -> {
                        accountGeneration += 1
                        refresh()
                        loadBuiltinModels()
                    }
                    else -> Unit
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = V2AppState(
                    boot = V2Boot.LOGIN,
                    bootError = readable(e),
                )
            }
        }
    }

    // ------------------------------------------------------------ 账号与设备

    fun onSignedIn(session: AccountSession) {
        accountGeneration += 1
        devicesJob?.cancel()
        devicesJob = null
        builtinModelsJob?.cancel()
        builtinModelsJob = null
        resetBuiltinModels()
        _state.value = _state.value.copy(boot = V2Boot.DEVICES, account = session, error = null)
        loadDevices()
        loadBuiltinModels()
    }

    fun loadDevices() {
        if (_state.value.account == null) return
        if (devicesJob?.isActive == true || _state.value.busyAction?.startsWith("device:") == true) return
        val generation = accountGeneration
        devicesJob = viewModelScope.launch {
            _state.value = _state.value.copy(loadingDevices = true, error = null)
            try {
                val (active, list) = FluxEnv.withAccount { session ->
                    session to accountDevices(session)
                }
                if (generation != accountGeneration ||
                    _state.value.account?.let { it.cloudUrl != active.cloudUrl || it.username != active.username } != false
                ) return@launch
                _state.value = _state.value.copy(
                    loadingDevices = false,
                    account = active,
                    devices = list,
                    error = null,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (generation != accountGeneration) return@launch
                _state.value = _state.value.copy(loadingDevices = false, error = readable(e))
            }
        }
    }

    fun selectDevice(device: DeviceInfo) {
        if (_state.value.account == null || devicesJob?.isActive == true) return
        if (!device.isOnline) {
            _state.value = _state.value.copy(
                error = "设备离线：先在 ${device.name} 上打开 Flux 并登录同一账号",
            )
            return
        }
        if (_state.value.busyAction != null) return
        viewModelScope.launch {
            _state.value = _state.value.copy(busyAction = "device:${device.deviceId}", error = null)
            try {
                val next = FluxEnv.connectAccountDevice(device)
                _state.value = V2AppState(
                    account = next,
                    boot = V2Boot.READY,
                    devices = _state.value.devices,
                    deviceLabel = device.name.ifBlank { "本机" },
                )
                refresh()
                loadBuiltinModels()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(busyAction = null, error = readable(e))
            }
        }
    }

    /** 手动连接保存成功后进入主界面。 */
    fun onManualConnected() {
        resetBuiltinModels()
        viewModelScope.launch {
            val config = runCatching { FluxEnv.settings.config.first() }
                .getOrDefault(ConnectionConfig())
            _state.value = _state.value.copy(
                boot = V2Boot.READY,
                account = null,
                deviceLabel = hostLabel(config.baseUrl),
                error = null,
            )
            refresh()
        }
    }

    /**
     * 「账号与安全」：先用当前登录态换一次性网页地址，再交给内置浏览器。
     *
     * access token 即将过期时先续期，并把新的 refresh / access token 合并写回，
     * 保留已选设备信息；失败只回调中文错误，不打开会落到未登录页的裸地址。
     */
    fun openAccountSecurity(onOpen: (String) -> Unit, onError: (String) -> Unit) {
        val session = _state.value.account
        when (
            decideAccountSecurityStart(
                signedIn = session?.isSignedIn == true,
                inFlight = accountSecurityJob?.isActive == true,
            )
        ) {
            AccountSecurityStart.SIGN_IN_REQUIRED -> {
                onError("请先登录 Flux 账号后再管理账号与安全")
                return
            }
            // 连点：第一次请求还在等 refresh / webSession，不要并发打开多个浏览器。
            AccountSecurityStart.ALREADY_RUNNING -> return
            AccountSecurityStart.START -> Unit
        }
        accountSecurityJob = viewModelScope.launch {
            try {
                val (active, url) = FluxEnv.withAccount { account ->
                    account to CloudApi(account.cloudUrl).webSession(account.accessToken)
                }
                _state.value = _state.value.copy(account = active)
                onOpen(url)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                onError(readable(e))
            }
        }
    }

    fun showDevices() {
        val account = _state.value.account
        leaveWorkspace()
        val boot = if (account == null) V2Boot.LOGIN else V2Boot.DEVICES
        _state.value = V2AppState(boot = boot, account = account)
        if (account != null) {
            loadDevices()
            loadBuiltinModels()
        }
    }

    private fun leaveWorkspace() {
        resetBuiltinModels()
        // Artifacts, designs and assistant data belong to the selected backend.
        workspaceViewModels.viewModelStore.clear()
        workspaceViewModels = newWorkspaceViewModels()
        viewModelScope.coroutineContext[Job]?.children?.forEach {
            if (it != accountExpiryJob) it.cancel()
        }
        V2Registry.agents = emptyList()
        V2Registry.devices = emptyList()
        V2Registry.models = emptyList()
        V2Registry.agentModels = emptyMap()
    }

    fun logout() {
        val account = _state.value.account
        leaveWorkspace()
        _state.value = V2AppState(boot = V2Boot.LOADING)
        viewModelScope.launch {
            _state.value = try {
                FluxEnv.signOut()
                V2AppState(boot = V2Boot.LOGIN)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                V2AppState(boot = V2Boot.DEVICES, account = account, error = "退出登录失败，请重试")
            }
        }
    }

    private fun resetBuiltinModels() {
        builtinModelsGeneration += 1
        builtinModelsJob?.cancel()
        builtinModelsJob = null
        _state.value = _state.value.copy(
            builtinModels = null,
            builtinModelsLoading = false,
            builtinModelsError = null,
        )
    }

    /** Only the latest request for the current account may publish balance or models. */
    fun loadBuiltinModels(force: Boolean = false) {
        if (_state.value.account == null) {
            if (_state.value.builtinModels != null || _state.value.builtinModelsLoading) resetBuiltinModels()
            return
        }
        if (builtinModelsJob?.isActive == true) return
        if (force) resetBuiltinModels()
        val generation = builtinModelsGeneration
        val account = _state.value.account ?: return
        val accountRequest = accountGeneration
        builtinModelsJob = viewModelScope.launch {
            _state.value = _state.value.copy(builtinModelsLoading = true, builtinModelsError = null)
            try {
                val (active, status) = FluxEnv.withAccount { session ->
                    session to builtinModelsApi(session.cloudUrl).builtinModels(session.accessToken)
                }
                val current = _state.value.account
                if (generation != builtinModelsGeneration ||
                    accountRequest != accountGeneration ||
                    current?.cloudUrl != active.cloudUrl || current.username != active.username
                ) return@launch
                _state.value = _state.value.copy(
                    account = active,
                    builtinModels = status,
                    builtinModelsLoading = false,
                    builtinModelsError = null,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (generation != builtinModelsGeneration || accountRequest != accountGeneration) return@launch
                if (e is AccountSessionExpired || (e is CloudApiException && e.httpStatus == 401)) {
                    val current = _state.value.account
                    if (current?.cloudUrl != account.cloudUrl || current.username != account.username) return@launch
                    leaveWorkspace()
                    _state.value = V2AppState(boot = V2Boot.LOGIN, bootError = SESSION_EXPIRED_MESSAGE)
                    return@launch
                }
                _state.value = _state.value.copy(
                    builtinModels = null,
                    builtinModelsLoading = false,
                    builtinModelsError = when {
                        e is CloudApiException && e.httpStatus == 401 -> SESSION_EXPIRED_MESSAGE
                        e is CloudApiException && e.httpStatus == 404 -> "当前账号云尚未提供内置模型服务"
                        else -> "内置模型状态暂时无法读取，请检查网络后重试"
                    },
                )
            }
        }
    }

    // ------------------------------------------------------------ 数据

    fun refresh(quiet: Boolean = false) {
        if (_state.value.boot != V2Boot.READY) return
        if (quiet && refreshJob?.isActive == true) return
        if (!quiet) refreshJob?.cancel()
        refreshJob = viewModelScope.launch {
            if (!quiet) _state.value = _state.value.copy(refreshing = true)
            try {
                val api = api()
                // 串行请求：并发失败时会整组取消（真机踩过坑）。
                val tasks = api.listTasks()
                val agents = runCatching { api.listAgents() }.getOrDefault(emptyList())
                val models = runCatching { api.dshStatus() }.getOrNull()
                    ?.model?.takeIf { it.isNotBlank() }?.let { listOf(it) } ?: emptyList()
                val mapped = agents.toV2Agents(tasks)
                V2Registry.agents = mapped
                V2Registry.models = models
                // 每个 Agent 的可用模型 = 原生模型 + 密钥库模型（带 keyId，切换时一起提交）
                val fallbackOptions = models.map { V2ModelOption(it, it) }
                V2Registry.agentModels = agents.associate { agent ->
                    val spec = agent.spec
                    agent.id to buildList {
                        spec?.models?.forEach {
                            add(V2ModelOption(it, sourceLabel = when (spec.runtime) {
                                "codex" -> "Codex 默认通道"
                                "claude-code" -> "Claude 默认通道"
                                else -> "默认通道"
                            }))
                        }
                        spec?.keyModels?.forEach {
                            add(V2ModelOption(
                                model = it.model,
                                label = "${it.model} · ${it.keyName}",
                                keyId = it.keyId,
                                sourceLabel = it.keyName,
                                sourceKind = it.providerTitle,
                            ))
                        }
                    }
                }
                V2Registry.devices = listOf(
                    V2Device(
                        name = _state.value.deviceLabel,
                        kind = deviceKindOf(_state.value.deviceLabel),
                        agents = mapped.map {
                            V2DeviceAgent(it.id, V2Registry.agentModels[it.id] ?: fallbackOptions)
                        },
                    ),
                )
                _state.value = _state.value.copy(
                    tasks = tasks,
                    agents = mapped,
                    models = models,
                    refreshing = false,
                    conversationsLoaded = true,
                    conversationsError = null,
                    error = null,
                )
                ensurePolling()
                // 额度只在显式刷新（进首页 / 切设备 / 下拉刷新）时读，静默轮询不额外打这个接口。
                if (!quiet) loadBilling()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(refreshing = false, conversationsError = readable(e))
            }
        }
    }

    fun setForeground(value: Boolean) {
        foreground = value
    }

    private fun ensurePolling() {
        if (pollingJob?.isActive == true) return
        pollingJob = viewModelScope.launch {
            while (isActive) {
                delay(POLL_INTERVAL_MS)
                if (!foreground) continue
                val current = _state.value
                if (current.boot != V2Boot.READY) continue
                val live = current.tasks.any { it.status.toV2TaskStatus().isActive }
                if (live) refresh(quiet = true)
            }
        }
    }

    // ------------------------------------------------------------ 套餐额度

    /**
     * 读成本中心视图；[sync] 为真时先让后端抓一次官方额度（OpenCode Go / arkcli / ChatGPT）。
     * 官方额度是可选动作：抓不到只影响官方百分比，本地账本照常展示；
     * 但失败原因要说清楚，不能悄悄吞掉后只留一句「对账失败」。
     */
    fun loadBilling(sync: Boolean = false) {
        if (billingJob?.isActive == true && !sync) return
        billingJob = viewModelScope.launch {
            _state.value = _state.value.copy(billingLoading = true, billingError = null)
            try {
                val api = api()
                val syncError = if (sync) {
                    runCatching { billingSyncFailure(api.refreshBilling()) }
                        .getOrElse { cause ->
                            "更新官方额度失败：" +
                                ((cause as? Exception)?.let(::readable) ?: cause.message ?: "未知错误")
                        }
                } else {
                    null
                }
                val overview = api.billingOverview()
                val prices = runCatching { api.billingPrices() }.getOrNull()
                _state.value = _state.value.copy(
                    billing = overview,
                    billingPrices = prices,
                    billingLoading = false,
                    billingError = syncError,
                )
            } catch (e: Exception) {
                _state.value = _state.value.copy(billingLoading = false, billingError = readable(e))
            }
        }
    }

    // ------------------------------------------------------------ 动作

    fun createTask(
        description: String,
        agentId: String?,
        decisionMode: String = "auto",
        permissionMode: String = "normal",
        model: String = "",
        keyId: String? = null,
        sourceRef: String? = null,
        attachmentIds: List<String> = emptyList(),
        origin: String = "chat",
        clientRequestId: String? = null,
        builtin: top.qiuli55.flux.mobile.data.BuiltinOffer? = null,
        /** 建任务失败：调用方用它在本地回滚乐观气泡，并保留草稿让用户直接重试。 */
        onFailed: (String) -> Unit = {},
        onCreated: (String) -> Unit,
    ) {
        val text = description.trim()
        if (text.isEmpty()) {
            Log.i(FLUX_UX_LOG_TAG, "createTask ignored: blank description")
            _state.value = _state.value.copy(error = "任务描述不能为空")
            return
        }
        if (_state.value.busyAction != null) {
            Log.i(FLUX_UX_LOG_TAG, "createTask ignored: busy=${_state.value.busyAction}")
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(busyAction = "create", error = null, notice = null)
            try {
                val task = api().createTask(
                    text,
                    agentId?.takeIf { it.isNotBlank() },
                    decisionMode,
                    permissionMode,
                    model.takeIf { it.isNotBlank() },
                    keyId?.takeIf { it.isNotBlank() },
                    builtin = builtin,
                    sourceRef = sourceRef,
                    attachmentIds = attachmentIds,
                    origin = origin,
                    clientRequestId = clientRequestId?.takeIf { it.isNotBlank() },
                )
                _state.value = _state.value.copy(busyAction = null)
                refresh(quiet = true)
                onCreated(task.id)
            } catch (e: Exception) {
                val message = readable(e)
                Log.w(
                    FLUX_UX_LOG_TAG,
                    "createTask failed origin=$origin textLen=${text.length} " +
                        "attachments=${attachmentIds.size} error=${message.take(160)}",
                )
                _state.value = _state.value.copy(busyAction = null, error = message)
                onFailed(message)
            }
        }
    }

    /**
     * 新建对话草稿区：把选中的文件逐个上传，结果通过回调交给页面的本地状态。
     * 附件状态不进 ViewModel，避免离开页面后还挂着一组没人用的草稿。
     */
    fun uploadDraftAttachments(
        uris: List<Uri>,
        resolver: ContentResolver,
        onUploaded: (UploadedAttachment) -> Unit,
        onError: (String) -> Unit,
        onFinished: () -> Unit,
    ) {
        if (uris.isEmpty()) {
            onFinished()
            return
        }
        viewModelScope.launch {
            val problems = mutableListOf<String>()
            try {
                val api = api()
                uris.forEach { uri ->
                    val picked = withContext(Dispatchers.IO) { readPickedAttachment(resolver, uri) }
                    if (picked == null) {
                        problems += "无法读取所选文件"
                        return@forEach
                    }
                    if (picked.size > UploadedAttachment.MAX_BYTES) {
                        problems += "「${picked.name}」超过 50MB，已跳过"
                        return@forEach
                    }
                    try {
                        val uploaded = api.uploadAttachment(
                            name = picked.name,
                            mime = picked.mime,
                            size = picked.size,
                        ) {
                            resolver.openInputStream(uri)
                                ?: throw FluxApiException("attachment_unreadable", "无法读取「${picked.name}」")
                        }
                        onUploaded(uploaded)
                    } catch (e: Exception) {
                        problems += readable(e)
                    }
                }
                if (problems.isNotEmpty()) onError(problems.take(2).joinToString("；"))
            } finally {
                onFinished()
            }
        }
    }

    /**
     * 设计稿当附件：先按设计稿 id 导出 SVG，再走同一条上传通道，不落地临时文件。
     * 上传结果通过回调交回页面，与 [uploadDraftAttachments] 的状态管理保持一致。
     */
    fun uploadDraftDesign(
        designId: String,
        name: String,
        onUploaded: (UploadedAttachment) -> Unit,
        onError: (String) -> Unit,
        onFinished: () -> Unit,
    ) {
        viewModelScope.launch {
            try {
                val api = api()
                val svg = api.exportDesignSvg(designId)
                val uploaded = api.uploadAttachment(
                    name = "${name.ifBlank { "design" }}.svg",
                    mime = "image/svg+xml",
                    size = svg.size.toLong(),
                ) { ByteArrayInputStream(svg) }
                onUploaded(uploaded)
            } catch (e: Exception) {
                onError(readable(e))
            } finally {
                onFinished()
            }
        }
    }

    /** 创作产物（文档 / 设计稿 / 页面）按固定版本结构化导出为新建对话草稿附件。 */
    fun uploadDraftCreation(
        artifact: Artifact,
        screenId: String? = null,
        onUploaded: (UploadedAttachment) -> Unit,
        onError: (String) -> Unit,
        onFinished: () -> Unit,
    ) {
        viewModelScope.launch {
            try {
                val uploaded = api().uploadArtifactForChat(artifact.id, screenId = screenId)
                onUploaded(uploaded)
            } catch (e: Exception) {
                onError(readable(e))
            } finally {
                onFinished()
            }
        }
    }

    /** 转发另一条对话的上下文作为新建对话草稿附件。 */
    fun uploadDraftForwardedTask(
        sourceTaskId: String,
        onUploaded: (UploadedAttachment) -> Unit,
        onError: (String) -> Unit,
        onFinished: () -> Unit,
    ) {
        viewModelScope.launch {
            try {
                val uploaded = api().forwardTaskUpload(sourceTaskId)
                onUploaded(uploaded)
            } catch (e: Exception) {
                onError(readable(e))
            } finally {
                onFinished()
            }
        }
    }

    // ------------------------------------------------------------ 密钥库

    fun loadKeys() {
        if (_state.value.keysLoading) return
        viewModelScope.launch {
            _state.value = _state.value.copy(keysLoading = true)
            try {
                val keys = api().listKeys()
                _state.value = _state.value.copy(keys = keys, keysLoading = false, error = null)
            } catch (e: Exception) {
                _state.value = _state.value.copy(keysLoading = false, error = readable(e))
            }
        }
    }

    /** 新建/修改密钥；onResult 的 error 为空串表示成功，notice 是成功后的提示（含连通性校验结果）。 */
    fun saveKey(
        keyId: String?,
        name: String,
        provider: String,
        baseUrl: String,
        anthropicBaseUrl: String = "",
        apiKey: String?,
        models: List<String>,
        profiles: Map<String, top.qiuli55.flux.mobile.data.ModelProfile> = emptyMap(),
        wireApi: String,
        enabled: Boolean,
        onResult: (error: String, notice: String) -> Unit,
    ) {
        viewModelScope.launch {
            try {
                val api = api()
                val saved = if (keyId.isNullOrBlank()) {
                    api.createKey(
                        name = name,
                        provider = provider,
                        baseUrl = baseUrl,
                        anthropicBaseUrl = anthropicBaseUrl,
                        apiKey = apiKey.orEmpty(),
                        models = models,
                        profiles = profiles,
                        wireApi = wireApi,
                        enabled = enabled,
                    )
                } else {
                    api.updateKey(
                        keyId = keyId,
                        name = name,
                        provider = provider,
                        baseUrl = baseUrl,
                        anthropicBaseUrl = anthropicBaseUrl,
                        apiKey = apiKey,
                        models = models,
                        profiles = profiles,
                        wireApi = wireApi,
                        enabled = enabled,
                    )
                }
                val keys = _state.value.keys
                val updated = if (keys.any { it.id == saved.id }) {
                    keys.map { if (it.id == saved.id) saved else it }
                } else {
                    keys + saved
                }
                _state.value = _state.value.copy(keys = updated, error = null)
                refresh(quiet = true)
                val probe = runCatching { api.probeKey(saved.id) }.getOrNull()
                onResult("", probeNotice(probe))
            } catch (e: Exception) {
                onResult(readable(e), "")
            }
        }
    }

    /** 保存后的连通性校验结果 → 一句提示；探测本身失败只降级为"未校验"，不影响保存结果。 */
    private fun probeNotice(result: KeyProbeResult?): String = when {
        result == null -> "已保存（未能校验连通性）"
        result.skipped -> "已保存 · ${result.error}"
        result.ok -> "已保存 · ${result.model} 连通性正常（${result.latencyMs} ms）"
        else -> "已保存，但${result.model} 校验失败：${result.error} ${result.detail}"
    }

    fun deleteKey(keyId: String, onResult: (String) -> Unit) {
        viewModelScope.launch {
            try {
                api().deleteKey(keyId)
                val keys = api().listKeys()
                _state.value = _state.value.copy(keys = keys, error = null)
                refresh(quiet = true)
                onResult("")
            } catch (e: Exception) {
                onResult(readable(e))
            }
        }
    }

    fun setKeyEnabled(keyId: String, enabled: Boolean, onResult: (String) -> Unit = {}) {
        viewModelScope.launch {
            try {
                api().setKeyEnabled(keyId, enabled)
                val keys = api().listKeys()
                _state.value = _state.value.copy(keys = keys, error = null)
                onResult("")
            } catch (e: Exception) {
                onResult(readable(e))
            }
        }
    }

    // ------------------------------------------------------------ 账号级用户记忆

    /** 打开面板时加载：条目 + 自动记录开关 + 云端就绪状态。 */
    fun loadMemories(force: Boolean = false) {
        if (_state.value.memoriesLoading && !force) return
        viewModelScope.launch {
            _state.value = _state.value.copy(memoriesLoading = true)
            try {
                val memories = api().listUserMemories()
                val settings = api().memorySettings()
                _state.value = _state.value.copy(
                    memories = memories,
                    memoriesLoading = false,
                    memoryAutoCapture = settings.autoCapture,
                    memoryCloudReady = settings.cloudReady,
                    memoryCloudError = settings.cloudError,
                    error = null,
                )
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    memoriesLoading = false,
                    memoryCloudError = readable(e),
                )
            }
        }
    }

    /** 手动添加一条记忆；onResult 为空串表示成功。 */
    fun addMemory(content: String, onResult: (String) -> Unit = {}) {
        val text = content.trim()
        if (text.isBlank()) {
            onResult("内容不能为空")
            return
        }
        if (_state.value.memorySaving) return
        viewModelScope.launch {
            _state.value = _state.value.copy(memorySaving = true)
            try {
                api().createUserMemory(text)
                val memories = api().listUserMemories()
                _state.value = _state.value.copy(
                    memories = memories,
                    memorySaving = false,
                    error = null,
                )
                onResult("")
            } catch (e: Exception) {
                _state.value = _state.value.copy(memorySaving = false)
                onResult(readable(e))
            }
        }
    }

    /** 修改一条记忆；云端同步失败时后端会退化为待补推，不影响本地内容。 */
    fun updateMemory(memoryId: String, content: String, onResult: (String) -> Unit = {}) {
        val text = content.trim()
        if (text.isBlank()) {
            onResult("内容不能为空")
            return
        }
        if (_state.value.memorySaving) return
        viewModelScope.launch {
            _state.value = _state.value.copy(memorySaving = true)
            try {
                api().updateUserMemory(memoryId, text)
                val memories = api().listUserMemories()
                _state.value = _state.value.copy(
                    memories = memories,
                    memorySaving = false,
                    error = null,
                )
                onResult("")
            } catch (e: Exception) {
                _state.value = _state.value.copy(memorySaving = false)
                onResult(readable(e))
            }
        }
    }

    fun deleteMemory(memoryId: String, onResult: (String) -> Unit = {}) {
        viewModelScope.launch {
            try {
                api().deleteUserMemory(memoryId)
                val memories = api().listUserMemories()
                _state.value = _state.value.copy(memories = memories, error = null)
                onResult("")
            } catch (e: Exception) {
                onResult(readable(e))
            }
        }
    }

    /** 自动记录开关；失败时回滚到服务端实际值。 */
    fun setMemoryAutoCapture(enabled: Boolean) {
        viewModelScope.launch {
            val previous = _state.value.memoryAutoCapture
            _state.value = _state.value.copy(memoryAutoCapture = enabled)
            try {
                api().setMemoryAutoCapture(enabled)
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    memoryAutoCapture = previous,
                    error = readable(e),
                )
            }
        }
    }

    /** 立即与账号云对一次账，然后刷新列表。 */
    fun syncMemories(onResult: (String) -> Unit = {}) {
        viewModelScope.launch {
            try {
                api().syncUserMemories()
                loadMemories(force = true)
                onResult("")
            } catch (e: Exception) {
                onResult(readable(e))
            }
        }
    }

    fun loadSubscriptionProfiles() {
        viewModelScope.launch {
            for (runtime in SubscriptionRuntime.entries) {
                val profiles = runCatching { api().subscriptionProfiles(runtime) }.getOrNull() ?: continue
                _state.value = _state.value.copy(subscriptionProfiles =
                    _state.value.subscriptionProfiles + (runtime to profiles))
            }
        }
    }

    fun selectSubscriptionProfile(runtime: SubscriptionRuntime, id: String?) {
        when (runtime) {
            SubscriptionRuntime.CODEX -> {
                if (_state.value.codexLoading) return
                codexLoginJob?.cancel()
                _state.value = _state.value.copy(codexProfileId = id, codexAccount = null, codexLogin = null)
                loadCodexAccount()
            }
            SubscriptionRuntime.CLAUDE -> {
                if (_state.value.claudeLoading) return
                claudeLoginJob?.cancel()
                _state.value = _state.value.copy(claudeProfileId = id, claudeAccount = null, claudeLogin = null)
                loadClaudeAccount()
            }
        }
    }

    fun createSubscriptionProfile(runtime: SubscriptionRuntime, name: String, models: List<String>) {
        viewModelScope.launch {
            try {
                val profile = api().createSubscriptionProfile(runtime, name, models)
                val existing = _state.value.subscriptionProfiles[runtime].orEmpty()
                _state.value = _state.value.copy(subscriptionProfiles =
                    _state.value.subscriptionProfiles + (runtime to (existing + profile)))
                selectSubscriptionProfile(runtime, profile.id)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(error = readable(e))
            }
        }
    }

    private fun refreshSubscriptionSources() {
        loadSubscriptionProfiles()
        refresh(quiet = true)
    }

    // ------------------------------------------------------------ ChatGPT 账号（Codex 订阅）

    /** 设置页打开时读取账号态；有进行中的设备码登录就继续轮询。 */
    fun loadCodexAccount(quiet: Boolean = false) {
        viewModelScope.launch {
            _state.value = _state.value.copy(codexLoading = true)
            try {
                val status = api().codexAccount(_state.value.codexProfileId)
                val active = status.pendingLogin ?: _state.value.codexLogin?.takeIf { it.isPending }
                _state.value = _state.value.copy(
                    codexAccount = status,
                    codexLogin = active,
                    codexLoading = false,
                )
                if (active != null) pollCodexLogin(active.loginId)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    codexLoading = false,
                    error = if (quiet) _state.value.error else "ChatGPT 订阅状态读取失败，${readable(e)}",
                )
            }
        }
    }

    fun startCodexLogin() {
        if (_state.value.codexLoading) return
        viewModelScope.launch {
            _state.value = _state.value.copy(codexLoading = true, error = null)
            try {
                val session = api().startCodexLogin(_state.value.codexProfileId)
                _state.value = _state.value.copy(codexLogin = session, codexLoading = false)
                if (session.isPending) pollCodexLogin(session.loginId)
            } catch (e: Exception) {
                _state.value = _state.value.copy(codexLoading = false, error = readable(e))
            }
        }
    }

    fun logoutCodexAccount() {
        if (_state.value.codexLoading) return
        codexLoginJob?.cancel()
        viewModelScope.launch {
            _state.value = _state.value.copy(codexLoading = true, error = null)
            try {
                val result = api().logoutCodexAccount(_state.value.codexProfileId)
                _state.value = _state.value.copy(
                    codexAccount = result.status,
                    codexLogin = null,
                    codexLoading = false,
                    notice = "已退出 ChatGPT 账号",
                )
                refreshSubscriptionSources()
            } catch (e: Exception) {
                _state.value = _state.value.copy(codexLoading = false, error = readable(e))
            }
        }
    }

    /** 设备码有效期 15 分钟：20 分钟内每 2 秒轮询，成功后刷新账号态。 */
    private fun pollCodexLogin(loginId: String) {
        codexLoginJob?.cancel()
        val profileId = _state.value.codexProfileId
        codexLoginJob = viewModelScope.launch {
            repeat(600) {
                delay(2000)
                val current = _state.value.codexLogin ?: return@launch
                if (current.loginId != loginId || !current.isPending) return@launch
                val next = runCatching { api().codexLoginState(loginId, profileId) }.getOrNull()
                    ?: return@repeat
                val refreshed = if (next.status == "success") {
                    runCatching { api().codexAccount(profileId) }.getOrNull()
                } else {
                    null
                }
                if (_state.value.codexProfileId != profileId || _state.value.codexLogin?.loginId != loginId) {
                    return@launch
                }
                _state.value = _state.value.copy(
                    codexLogin = next,
                    codexAccount = refreshed ?: _state.value.codexAccount,
                    notice = if (next.status == "success") "ChatGPT 账号已连接" else _state.value.notice,
                )
                if (!next.isPending) {
                    if (next.status == "success") refreshSubscriptionSources()
                    return@launch
                }
            }
        }
    }

    // ------------------------------------------------------------ Claude Code 订阅（claude.ai）

    /** 统一订阅入口打开时读取 Claude 登录态；有进行中的登录就继续轮询。 */
    fun loadClaudeAccount(quiet: Boolean = false) {
        viewModelScope.launch {
            _state.value = _state.value.copy(claudeLoading = true)
            try {
                val status = api().claudeAccount(_state.value.claudeProfileId)
                val active = status.pendingLogin
                    ?: _state.value.claudeLogin?.takeIf { it.isPending }
                _state.value = _state.value.copy(
                    claudeAccount = status,
                    claudeLogin = active,
                    claudeLoading = false,
                )
                if (active != null) pollClaudeLogin(active.loginId)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    claudeLoading = false,
                    error = if (quiet) _state.value.error else "Claude Code 订阅状态读取失败，${readable(e)}",
                )
            }
        }
    }

    fun startClaudeLogin() {
        if (_state.value.claudeLoading) return
        viewModelScope.launch {
            _state.value = _state.value.copy(claudeLoading = true, error = null)
            try {
                val session = api().startClaudeLogin(_state.value.claudeProfileId)
                _state.value = _state.value.copy(claudeLogin = session, claudeLoading = false)
                if (session.isPending) pollClaudeLogin(session.loginId)
            } catch (e: Exception) {
                _state.value = _state.value.copy(claudeLoading = false, error = readable(e))
            }
        }
    }

    /** 用户在浏览器授权页拿到 `code#state` 后粘回；后端转交 CLI 换票。 */
    fun submitClaudeLoginCode(loginId: String, code: String, onResult: (String?) -> Unit = {}) {
        if (code.isBlank()) {
            onResult("请先粘贴授权页给出的授权码")
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(claudeLoading = true, error = null)
            try {
                val session = api().submitClaudeLoginCode(loginId, code.trim(), _state.value.claudeProfileId)
                _state.value = _state.value.copy(claudeLogin = session, claudeLoading = false)
                if (session.isPending) pollClaudeLogin(session.loginId)
                if (session.status == "success") {
                    loadClaudeAccount()
                    refreshSubscriptionSources()
                }
                onResult(null)
            } catch (e: Exception) {
                val message = readable(e)
                _state.value = _state.value.copy(claudeLoading = false, error = message)
                onResult(message)
            }
        }
    }

    fun logoutClaudeAccount() {
        if (_state.value.claudeLoading) return
        claudeLoginJob?.cancel()
        viewModelScope.launch {
            _state.value = _state.value.copy(claudeLoading = true, error = null)
            try {
                val result = api().logoutClaudeAccount(_state.value.claudeProfileId)
                _state.value = _state.value.copy(
                    claudeAccount = result.status,
                    claudeLogin = null,
                    claudeLoading = false,
                    notice = "已退出 Claude Code 订阅",
                )
                refreshSubscriptionSources()
            } catch (e: Exception) {
                _state.value = _state.value.copy(claudeLoading = false, error = readable(e))
            }
        }
    }

    /** setup-token 的授权码通常 10 分钟内有效：20 分钟内每 2 秒轮询。 */
    private fun pollClaudeLogin(loginId: String) {
        claudeLoginJob?.cancel()
        val profileId = _state.value.claudeProfileId
        claudeLoginJob = viewModelScope.launch {
            repeat(600) {
                delay(2000)
                val current = _state.value.claudeLogin ?: return@launch
                if (current.loginId != loginId || !current.isPending) return@launch
                val next = runCatching { api().claudeLoginState(loginId, profileId) }.getOrNull()
                    ?: return@repeat
                val refreshed = if (next.status == "success") {
                    runCatching { api().claudeAccount(profileId) }.getOrNull()
                } else {
                    null
                }
                if (_state.value.claudeProfileId != profileId || _state.value.claudeLogin?.loginId != loginId) {
                    return@launch
                }
                _state.value = _state.value.copy(
                    claudeLogin = next,
                    claudeAccount = refreshed ?: _state.value.claudeAccount,
                    notice = if (next.status == "success") {
                        "Claude Code 订阅已连接"
                    } else {
                        _state.value.notice
                    },
                )
                if (!next.isPending) {
                    if (next.status == "success") refreshSubscriptionSources()
                    return@launch
                }
            }
        }
    }

    // ------------------------------------------------------------ 连接器设置（内置 + 自定义 MCP）

    /** 进入连接器页 / 「我的」时读取列表；[quiet] 用于页面切换时的静默刷新。 */
    fun loadConnectors(quiet: Boolean = false) {
        if (quiet && connectorsJob?.isActive == true) return
        connectorsJob?.cancel()
        connectorsJob = viewModelScope.launch {
            if (!quiet) _state.value = _state.value.copy(connectorsLoading = true)
            try {
                val page = api().listMcpConnectors()
                _state.value = _state.value.copy(
                    connectors = page.items,
                    connectorsLoading = false,
                    connectorsError = null,
                )
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    connectorsLoading = false,
                    connectorsError = readable(e),
                )
            }
        }
    }

    /**
     * 添加自定义连接器：后端会先做 MCP 握手 + tools/list，成功才落盘。
     * 失败原因通过 [onResult] 回给表单，输入内容由界面保留。
     */
    fun addConnector(name: String, url: String, onResult: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                val item = api().addMcpConnector(name.trim(), url.trim())
                loadConnectors(quiet = true)
                _state.value = _state.value.copy(notice = "${item.name} 已连接")
                onResult(null)
            } catch (e: Exception) {
                onResult(readable(e))
            }
        }
    }

    /** 重新测试连接器；返回失败原因（null = 已恢复连接）。 */
    fun probeConnector(connectorId: String, onResult: (String?) -> Unit) {
        viewModelScope.launch {
            try {
                val item = api().probeMcpConnector(connectorId)
                loadConnectors(quiet = true)
                if (item.status == "connected") {
                    _state.value = _state.value.copy(notice = "${item.name} 已恢复连接")
                    onResult(null)
                } else {
                    onResult(item.error ?: "连接失败，请检查服务器 URL")
                }
            } catch (e: Exception) {
                onResult(readable(e))
            }
        }
    }

    fun deleteConnector(connectorId: String, onResult: (String?) -> Unit = {}) {
        viewModelScope.launch {
            try {
                api().deleteMcpConnector(connectorId)
                _state.value = _state.value.copy(
                    connectors = _state.value.connectors.filterNot { it.id == connectorId },
                    notice = "连接器已移除",
                )
                onResult(null)
            } catch (e: Exception) {
                onResult(readable(e))
            }
        }
    }

    // ------------------------------------------------------------ GitHub 账号（全仓库读写）

    /** 进入连接器页时读取 GitHub 账号态；已连接就顺带拉一次仓库。 */
    fun loadGitHubAccount() {
        viewModelScope.launch {
            _state.value = _state.value.copy(githubLoading = true)
            try {
                val status = api().githubAccount()
                _state.value = _state.value.copy(
                    githubAccount = status,
                    githubLoading = false,
                )
                if (status.loggedIn && _state.value.githubRepos.isEmpty()) loadGitHubRepos()
            } catch (e: Exception) {
                _state.value = _state.value.copy(githubLoading = false, error = readable(e))
            }
        }
    }

    /**
     * 授权码登录第一步：向后端要 GitHub 授权页地址。
     * 地址放进 [V2AppState.githubAuthorizeUrl]，由根容器用系统浏览器打开。
     */
    fun startGitHubLogin() {
        viewModelScope.launch {
            _state.value = _state.value.copy(githubLoading = true, error = null)
            try {
                val start = api().startGitHubLogin()
                if (!start.oauthReady) {
                    _state.value = _state.value.copy(
                        githubLoading = false,
                        error = "服务端尚未配置 GitHub OAuth App 的 client_secret，暂时无法完成授权",
                    )
                    return@launch
                }
                if (start.authorizeUrl.isBlank()) {
                    _state.value = _state.value.copy(
                        githubLoading = false,
                        error = "服务端没有返回 GitHub 授权地址，请稍后重试",
                    )
                    return@launch
                }
                _state.value = _state.value.copy(
                    githubLoading = false,
                    githubAuthorizeUrl = start.authorizeUrl,
                )
            } catch (e: Exception) {
                _state.value = _state.value.copy(githubLoading = false, error = readable(e))
            }
        }
    }

    /** 浏览器已打开授权页，清掉一次性地址，避免重组时重复跳转。 */
    fun clearGitHubAuthorizeUrl() {
        _state.value = _state.value.copy(githubAuthorizeUrl = null)
    }

    /** 授权码回跳：把 code + state 交给后端换票，成功后刷新账号与仓库。 */
    fun completeGitHubLogin(code: String, state: String) {
        if (code.isBlank() || state.isBlank()) return
        viewModelScope.launch {
            _state.value = _state.value.copy(githubLoading = true, error = null)
            try {
                val status = api().completeGitHubLogin(code, state)
                _state.value = _state.value.copy(
                    githubAccount = status,
                    githubLoading = false,
                    notice = "GitHub 账号已连接",
                )
                loadGitHubRepos()
            } catch (e: Exception) {
                _state.value = _state.value.copy(githubLoading = false, error = readable(e))
            }
        }
    }

    fun logoutGitHubAccount() {
        viewModelScope.launch {
            _state.value = _state.value.copy(githubLoading = true, error = null)
            try {
                val result = api().logoutGitHub()
                _state.value = _state.value.copy(
                    githubAccount = result.status,
                    githubRepos = emptyList(),
                    githubLoading = false,
                    notice = "已退出 GitHub 账号",
                )
            } catch (e: Exception) {
                _state.value = _state.value.copy(githubLoading = false, error = readable(e))
            }
        }
    }

    fun loadGitHubRepos() {
        viewModelScope.launch {
            _state.value = _state.value.copy(githubReposLoading = true)
            try {
                val page = api().githubRepos(page = 1, perPage = 50)
                _state.value = _state.value.copy(
                    githubRepos = page.repos,
                    githubReposLoading = false,
                )
            } catch (e: Exception) {
                _state.value = _state.value.copy(githubReposLoading = false, error = readable(e))
            }
        }
    }

    fun approveDecision(taskId: String, decisionId: String) {
        val decision = _state.value.tasks.firstOrNull { it.id == taskId }?.pendingDecision
        val option = decision?.options?.firstOrNull { it.recommended }?.label
            ?: decision?.options?.firstOrNull()?.label
        chooseDecision(taskId, decisionId, option, reject = false)
    }

    fun rejectDecision(taskId: String, decisionId: String) =
        chooseDecision(taskId, decisionId, null, reject = true)

    private fun chooseDecision(taskId: String, decisionId: String, option: String?, reject: Boolean) =
        runAction("decision:$decisionId") {
            api().chooseDecision(
                taskId = taskId,
                decisionId = decisionId,
                action = if (reject) "reject" else "choose",
                option = option,
                note = null,
            )
            if (reject) "已拒绝该决策" else "已提交你的选择"
        }

    fun startTask(taskId: String) = runAction("start:$taskId") {
        api().startTask(taskId)
        "已开始执行"
    }

    fun cancelTask(taskId: String) = runAction("cancel:$taskId") {
        api().cancelTask(taskId)
        "任务已取消"
    }

    /** 删除一段对话（任务 + 消息 + 运行记录）；失败文案回传给删除面板。 */
    fun deleteConversation(taskId: String, onResult: (String) -> Unit) {
        if (_state.value.busyAction != null) {
            onResult("有操作正在进行，稍后再试")
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(busyAction = "delete:$taskId", error = null, notice = null)
            try {
                api().deleteTask(taskId)
                // 先本地摘掉再刷新：正在进行的轮询可能带着旧列表晚到，避免对话短暂复活。
                _state.value = _state.value.copy(
                    busyAction = null,
                    notice = "对话已删除",
                    tasks = _state.value.tasks.filterNot { it.id == taskId },
                )
                refresh(quiet = true)
                onResult("")
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(busyAction = null)
                onResult(e.message)
            } catch (e: Exception) {
                _state.value = _state.value.copy(busyAction = null)
                onResult(readable(e))
            }
        }
    }

    fun interruptTask(taskId: String) = runAction("interrupt:$taskId") {
        val runId = _state.value.tasks.firstOrNull { it.id == taskId }?.runId
            ?: throw FluxApiException("no_run", "任务还没有运行记录")
        api().interruptRun(runId)
        "已请求停止 Agent"
    }

    fun dismissFinished() {
        _state.value = _state.value.copy(hideFinished = true)
    }

    fun clearMessages() {
        _state.value = _state.value.copy(notice = null, error = null)
    }

    private fun runAction(key: String, block: suspend (FluxApi) -> String) {
        if (_state.value.busyAction != null) return
        viewModelScope.launch {
            _state.value = _state.value.copy(busyAction = key, error = null, notice = null)
            try {
                val note = block(api())
                _state.value = _state.value.copy(busyAction = null, notice = note)
                refresh(quiet = true)
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(busyAction = null, error = e.message)
            } catch (e: Exception) {
                _state.value = _state.value.copy(busyAction = null, error = readable(e))
            }
        }
    }

    override fun onCleared() {
        bootJob?.cancel()
        devicesJob?.cancel()
        refreshJob?.cancel()
        pollingJob?.cancel()
        workspaceViewModels.viewModelStore.clear()
        super.onCleared()
    }

    companion object {
        private const val POLL_INTERVAL_MS = 3000L
    }
}

// ---------------------------------------------------------------- 映射

internal val Task.isFinished: Boolean
    get() = status.toV2TaskStatus().isFinished

internal fun Task.firstLine(max: Int = 60): String =
    description.lineSequence()
        .map { it.trim() }
        .firstOrNull { it.isNotEmpty() }
        ?.take(max)
        ?: "未命名任务"

private fun hostLabel(baseUrl: String): String =
    runCatching { java.net.URI(baseUrl).host }.getOrNull()?.takeIf { it.isNotBlank() } ?: "本机"

private fun deviceKindOf(label: String): V2DeviceKind {
    val name = label.lowercase()
    return when {
        name.contains("mac") || name.contains("book") -> V2DeviceKind.LAPTOP
        name.contains("phone") || name.contains("iphone") || name.contains("android") ||
            name.contains("pixel") || name.contains("mate") || name.contains("mi ") -> V2DeviceKind.PHONE
        else -> V2DeviceKind.DESKTOP
    }
}

internal fun readable(e: Exception): String = when (e) {
    is FluxApiException -> e.message
    // 网络层异常的原生 message 往往是一串英文类名，直接摆在页面上用户读不懂
    is java.net.UnknownHostException -> "连不上服务器，请检查网络或地址"
    is java.net.SocketTimeoutException -> "请求超时，请稍后重试"
    is java.net.ConnectException -> "无法连接服务器，请确认服务在运行"
    is java.net.NoRouteToHostException -> "网络不可达，请检查网络连接"
    is javax.net.ssl.SSLException -> "HTTPS 证书校验失败，请检查服务器证书"
    else -> e.message?.takeIf { it.isNotBlank() } ?: (e::class.simpleName ?: "操作失败")
}

private val agentTints = listOf(
    V2Colors.accent,
    V2Colors.violet,
    V2Colors.emerald,
    V2Colors.amber700,
    V2Colors.indigo,
)

internal fun List<Agent>.toV2Agents(tasks: List<Task>): List<V2Agent> =
    mapIndexed { index, agent ->
        val name = agentDisplayName(agent.spec?.name?.takeIf { it.isNotBlank() } ?: agent.id.take(12))
        val running = tasks.count {
            it.agentId == agent.id && it.status.toV2TaskStatus() == V2TaskStatus.RUNNING
        }
        V2Agent(
            id = agent.id,
            name = name,
            role = agent.spec?.role?.takeIf { it.isNotBlank() }
                ?: agent.state.takeIf { it.isNotBlank() }
                ?: "Agent",
            load = if (running > 0) 100 else 0,
            running = running,
            tint = agentTints[index % agentTints.size],
            nativeStreaming = agent.spec?.nativeStreaming ?: true,
            runtime = agent.spec?.runtime.orEmpty(),
            permissionModes = agent.spec?.permissionModes.orEmpty(),
        )
    }

internal fun Task.toV2Conversation(device: String): V2Conversation = V2Conversation(
    id = id,
    agentId = agentId.orEmpty(),
    title = firstLine(40),
    device = device,
    source = "desktop",
    updated = relativeTime(createdAt),
    unread = if (pendingDecision != null) 1 else 0,
    messages = emptyList(),
    status = status.takeIf { it.isNotBlank() }?.toV2TaskStatus(),
    statusNote = resultSummary(),
)

internal fun Task.toV2Task(): V2Task {
    val mapped = status.toV2TaskStatus()
    return V2Task(
        id = id,
        title = firstLine(),
        agentId = agentId.orEmpty(),
        priority = when {
            priority <= 50 -> "P1"
            priority <= 100 -> "P2"
            else -> "P3"
        },
        status = mapped,
        // 服务端没有进度字段：运行中用 -1 表示「进度未知」。
        progress = when (mapped) {
            V2TaskStatus.RUNNING -> -1
            V2TaskStatus.DONE -> 100
            else -> 0
        },
        note = resultSummary(),
    )
}

private fun Task.resultSummary(): String? {
    val element = result ?: return null
    return runCatching {
        when (element) {
            is JsonPrimitive -> element.content.take(120)
            is JsonObject -> (element["summary"] ?: element["message"] ?: element["text"])
                ?.let { it as? JsonPrimitive }
                ?.content
                ?.take(120)
            else -> null
        }
    }.getOrNull()?.takeIf { it.isNotBlank() }
}

private val highRiskWords = listOf(
    "删除", "清空", "覆盖", "重置", "格式化", "迁移", "生产", "回滚",
    "rm -rf", "drop ", "truncate", "delete", "force", "destructive", "migrate",
)

internal fun Task.toV2Decision(): V2Decision? {
    val decision = pendingDecision ?: return null
    val corpus = buildString {
        append(decision.question.orEmpty())
        append(' ')
        append(decision.context.orEmpty())
        append(' ')
        append(decision.recommendation.orEmpty())
        decision.options.forEach {
            append(' ')
            append(it.label)
            append(' ')
            append(it.description.orEmpty())
            append(' ')
            append(it.impact.orEmpty())
        }
        append(' ')
        append(confirmation?.items?.joinToString(" ") { "${it.label} ${it.value}" }.orEmpty())
    }.lowercase()
    val high = highRiskWords.any { corpus.contains(it) }
    val impact = buildList {
        confirmation?.items?.take(3)?.forEach {
            if (it.label.isNotBlank() || it.value.isNotBlank()) {
                add(V2Impact(it.label.ifBlank { "确认项" }, it.value.ifBlank { "—" }, high))
            }
        }
        if (isEmpty()) {
            add(V2Impact("影响范围", if (high) "高风险" else "可控", high))
            add(V2Impact("可撤销", if (high) "否" else "是", high))
            add(V2Impact("确认方式", "需人工", false))
        }
    }
    val recommendation = decision.recommendation?.takeIf { it.isNotBlank() }
    val recommended = decision.options.firstOrNull { it.recommended }
    return V2Decision(
        id = decision.id ?: "$id-d",
        risk = if (high) V2Risk.HIGH else V2Risk.MEDIUM,
        age = relativeTime(createdAt),
        agentId = agentId.orEmpty(),
        title = decision.question?.takeIf { it.isNotBlank() } ?: firstLine(80),
        reason = decision.context?.takeIf { it.isNotBlank() }
            ?: recommendation
            ?: "Agent 需要你的确认后才会继续执行。",
        eta = "确认后继续",
        reversible = !high,
        taskTitle = firstLine(40),
        impact = impact,
        sql = recommendation
            ?: recommended?.impact?.takeIf { it.isNotBlank() }
            ?: "等待确认后继续执行",
        notes = decision.options.mapNotNull { option ->
            option.description?.takeIf { it.isNotBlank() }
                ?.let { "${option.label}${if (option.recommended) "（推荐）" else ""}：$it" }
        }.take(3),
        taskId = id,
    )
}

// ---------------------------------------------------------------- 时间

internal fun parseEpochSeconds(raw: String?): Long? {
    if (raw.isNullOrBlank()) return null
    val text = raw.trim()
    return runCatching { Instant.parse(text).epochSecond }.getOrElse {
        runCatching { OffsetDateTime.parse(text).toInstant().epochSecond }.getOrElse {
            runCatching {
                // 后端给的时间戳是 UTC 且不带时区后缀（如 2026-10-22T09:07:56），
                // 不能按本机时区解析，否则会整体偏移 8 小时。
                LocalDateTime.parse(text.replace(' ', 'T')).toInstant(ZoneOffset.UTC).epochSecond
            }.getOrElse {
                runCatching {
                    SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).apply {
                        timeZone = TimeZone.getTimeZone("UTC")
                    }.parse(text)?.time?.div(1000)
                }.getOrNull()
            }
        }
    }
}

internal fun relativeTime(raw: String?): String {
    val epoch = parseEpochSeconds(raw) ?: return "刚刚"
    val diff = (System.currentTimeMillis() / 1000 - epoch).coerceAtLeast(0)
    return when {
        diff < 60 -> "刚刚"
        diff < 3600 -> "${diff / 60} 分钟前"
        diff < 86_400 -> "${diff / 3600} 小时前"
        diff < 86_400 * 7 -> "${diff / 86_400} 天前"
        else -> SimpleDateFormat("MM-dd", Locale.getDefault()).format(Date(epoch * 1000))
    }
}

// ---------------------------------------------------------------- 账号与安全入口

/** 打开「账号与安全」前的决策：未登录优先于「已有请求在途」。 */
internal enum class AccountSecurityStart { SIGN_IN_REQUIRED, ALREADY_RUNNING, START }

internal fun decideAccountSecurityStart(
    signedIn: Boolean,
    inFlight: Boolean,
): AccountSecurityStart = when {
    !signedIn -> AccountSecurityStart.SIGN_IN_REQUIRED
    inFlight -> AccountSecurityStart.ALREADY_RUNNING
    else -> AccountSecurityStart.START
}
