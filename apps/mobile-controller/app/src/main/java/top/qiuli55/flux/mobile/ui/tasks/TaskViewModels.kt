package top.qiuli55.flux.mobile.ui.tasks

import java.util.UUID
import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Log
import androidx.lifecycle.viewModelScope
import java.io.ByteArrayInputStream
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.sse.EventSource
import top.qiuli55.flux.mobile.data.ConversationQueue
import top.qiuli55.flux.mobile.data.Agent
import top.qiuli55.flux.mobile.data.Artifact
import top.qiuli55.flux.mobile.data.Change
import top.qiuli55.flux.mobile.data.DraftScope
import top.qiuli55.flux.mobile.data.DraftStore
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.BuiltinPolicy
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.data.TaskHandoff
import top.qiuli55.flux.mobile.data.Run
import top.qiuli55.flux.mobile.data.RunTrace
import top.qiuli55.flux.mobile.data.RunTarget
import top.qiuli55.flux.mobile.data.StopResult
import top.qiuli55.flux.mobile.data.stopReviewedRun
import top.qiuli55.flux.mobile.data.stopNotice
import top.qiuli55.flux.mobile.data.canChange
import top.qiuli55.flux.mobile.data.changeReviewedQueue
import top.qiuli55.flux.mobile.data.Decision
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.TaskContextUsage
import top.qiuli55.flux.mobile.data.TaskMessage
import top.qiuli55.flux.mobile.data.TaskRunSummary
import top.qiuli55.flux.mobile.data.TaskStreamEvent
import top.qiuli55.flux.mobile.data.UploadedAttachment
import top.qiuli55.flux.mobile.ui.FluxViewModel
import top.qiuli55.flux.mobile.ui.changes.formatChangeOutcome
import top.qiuli55.flux.mobile.ui.v2.FLUX_STREAM_LOG_TAG
import top.qiuli55.flux.mobile.ui.v2.StreamApply
import top.qiuli55.flux.mobile.ui.v2.StreamUiSnapshot
import top.qiuli55.flux.mobile.ui.v2.TaskStreamReducer
import top.qiuli55.flux.mobile.ui.v2.canAnswerDecision
import top.qiuli55.flux.mobile.ui.v2.canSubmitChoice
import top.qiuli55.flux.mobile.ui.v2.isFinished
import top.qiuli55.flux.mobile.ui.v2.readable
import top.qiuli55.flux.mobile.ui.v2.reconnectDelayMs

// ---------------------------------------------------------------- 任务列表

data class TaskListUiState(
    val loading: Boolean = true,
    val refreshing: Boolean = false,
    val creating: Boolean = false,
    val tasks: List<Task> = emptyList(),
    val agents: List<Agent> = emptyList(),
    val error: String? = null,
)

class TaskListViewModel : FluxViewModel() {

    private var refreshJob: Job? = null
    private val _state = MutableStateFlow(TaskListUiState())
    val state = _state.asStateFlow()

    init { refresh() }

    fun refresh() {
        refreshJob?.cancel()
        refreshJob = viewModelScope.launch {
            _state.value = _state.value.copy(
                loading = _state.value.tasks.isEmpty(),
                refreshing = true,
                error = null,
            )
            try {
                val api = api()
                // 顺序调用：两个请求互不依赖，用 async 时任一失败会取消整组，
                // 异常还可能绕过 catch 直接打到主线程（真机崩溃过），不如直接串行。
                val tasks = api.listTasks()
                val agents = runCatching { api.listAgents() }.getOrDefault(emptyList())
                _state.value = _state.value.copy(
                    loading = false,
                    refreshing = false,
                    tasks = tasks,
                    agents = agents,
                )
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(loading = false, refreshing = false, error = e.message)
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    loading = false,
                    refreshing = false,
                    error = e.message ?: "加载失败",
                )
            }
        }
    }

    fun createTask(description: String, decisionMode: String, onCreated: (String) -> Unit) {
        val cleanDescription = description.trim()
        if (cleanDescription.isEmpty() || _state.value.creating) {
            if (cleanDescription.isEmpty()) {
                _state.value = _state.value.copy(error = "任务描述不能为空")
            }
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(creating = true, error = null)
            try {
                val agentId = _state.value.agents.firstOrNull { it.spec?.name == "flux-builtin" }?.id
                    ?: _state.value.agents.firstOrNull()?.id
                val task = api().createTask(cleanDescription, agentId, decisionMode)
                _state.value = _state.value.copy(creating = false)
                refresh()
                onCreated(task.id)
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(creating = false, error = e.message)
            } catch (e: Exception) {
                _state.value = _state.value.copy(creating = false, error = e.message ?: "创建失败")
            }
        }
    }
}

// ---------------------------------------------------------------- 任务详情

data class TaskDetailUiState(
    val queue: ConversationQueue = ConversationQueue(),
    val stoppingRunId: String? = null,
    val queuePreviews: Map<String, String> = emptyMap(),
    val loading: Boolean = true,
    val task: Task? = null,
    val messages: List<TaskMessage> = emptyList(),
    val changes: List<Change> = emptyList(),
    val run: Run? = null,
    val error: String? = null,
    val notice: String? = null,
    val sending: Boolean = false,
    val sendError: String? = null,
    val busyAction: String? = null,
    val draft: String = "",
    //: 流式回复 + 执行过程 + 连接状态：由 TaskStreamReducer 归约后的不可变快照。
    //: UI 只消费快照；增量在 ViewModel 里按帧合并，不再每条事件都整页重组。
    val stream: StreamUiSnapshot = StreamUiSnapshot(),
    //: 每一轮 Run 的摘要（耗时 / 改动 / 命令 / 读取）：对话里的「任务耗时」入口靠它
    val runs: List<TaskRunSummary> = emptyList(),
    //: 正在查看的 Run 轨迹：非空时详情弹层打开
    val traceRunId: String? = null,
    val trace: RunTrace? = null,
    val traceLoading: Boolean = false,
    //: 上下文占用（「上下文快满」提醒的唯一口径）
    val contextUsage: TaskContextUsage? = null,
    //: 用户点过「继续聊」的等级（warning / full）：同一等级不再打扰，涨档再提醒
    val contextDismissedLevel: String? = null,
    val handoffBusy: Boolean = false,
    //: 已上传、等待随下一条消息发送的附件；发送成功才清空，失败保留便于重试
    val pendingAttachments: List<UploadedAttachment> = emptyList(),
    //: 附件上传中：禁止发送，UI 显示「上传中…」
    val uploading: Boolean = false,
    //: 停止请求失联后的待确认态：恢复连接或回前台时查原任务，仍在运行则恢复可点击停止
    val cancelPendingVerify: Boolean = false,
    //: 提案操作丢回执后的待确认 changeId：联网/回前台自动回查结果
    val pendingVerifyChangeId: String? = null,
)

/** 关闭本次提示，继续保留已恢复的草稿。 */
internal fun TaskDetailUiState.withDismissedNotice(): TaskDetailUiState =
    copy(notice = null, error = null, sendError = null)

/**
 * 开始新一轮发送：清掉上一轮遗留的状态提示（任务已取消 / 已切换模型 / 已排队切换 Agent 等）。
 *
 * 这些提示不是发送失败；若继续留着，发送成功后 UI 可能把它们误判成本轮失败而不清空草稿。
 * 真正的发送失败由 [TaskDetailUiState.sendError] 表达，后台刷新不会清掉它。
 */
internal fun TaskDetailUiState.withSendStarted(): TaskDetailUiState =
    copy(
        sending = true,
        sendError = null,
        error = null,
        notice = null,
        draft = "",
        pendingAttachments = emptyList(),
    )

/**
 * 把一次成功的刷新并入当前 UI 状态。
 *
 * 只覆盖服务端数据与错误位；[TaskDetailUiState.notice] 原样保留：用户刚用 X 关掉的
 * 会话提示（已切换模型 / 已排队切换 Agent 等），不能因为一次轮询或下拉刷新又出现在
 * 输入区上方。新的提示只由明确的用户操作写入，刷新不负责「补回」。
 */
/** 停止状态机转换：用于单测覆盖「点击停止 -> 断网待确认 -> 重连回查」全链路。 */
internal fun TaskDetailUiState.withCancelStarted(): TaskDetailUiState =
    copy(busyAction = "cancel", cancelPendingVerify = false, error = null, notice = "正在停止")

internal fun TaskDetailUiState.withCancelFailed(): TaskDetailUiState =
    copy(busyAction = null, cancelPendingVerify = true, notice = null, error = "停止结果待确认")

internal fun TaskDetailUiState.withCancelConfirmed(task: Task): TaskDetailUiState =
    copy(
        busyAction = null, cancelPendingVerify = false, task = task, error = null,
        notice = task.stopNotice(task.id),
    )

internal fun TaskDetailUiState.withRefreshResult(
    task: Task,
    messages: List<TaskMessage>,
    changes: List<Change>,
    contextUsage: TaskContextUsage?,
    run: Run?,
    runs: List<TaskRunSummary>,
    stream: StreamUiSnapshot,
): TaskDetailUiState {
    val reconciledCancelNotice = when {
        cancelPendingVerify && (task.status == "cancelled" || task.status == "canceled") -> "已停止"
        else -> notice
    }
    val verifiedChange = pendingVerifyChangeId?.let { cid -> changes.firstOrNull { it.id == cid } }
    val changeOutcome = verifiedChange?.let { formatChangeOutcome(it) }
    return copy(
        loading = false,
        error = if (changeOutcome?.second == true) changeOutcome.first else null,
        notice = when {
            changeOutcome != null && !changeOutcome.second -> changeOutcome.first
            else -> reconciledCancelNotice
        },
        cancelPendingVerify = false,
        pendingVerifyChangeId = null,
        task = task,
        messages = messages,
        changes = changes,
        contextUsage = contextUsage ?: this.contextUsage,
        run = run,
        runs = runs,
        stream = stream,
    )
}

/** 上下文提醒是否该出现：normal 不提醒；同一等级点过「继续聊」就不再打扰。 */
internal fun shouldPromptContext(usage: TaskContextUsage?, dismissedLevel: String?): Boolean =
    usage != null && usage.level != "normal" && usage.level != dismissedLevel

/**
 * 对话页能不能切换 Agent：执行中也可以——切换会排队到本轮结束后生效
 * （`pending_agent_id`），当前这一轮仍由原 Agent 跑完；已结束的对话立即生效。
 */
internal fun canSwitchTaskAgent(task: Task?): Boolean = task != null

/**
 * 能不能切换模型：执行中不行（模型只影响下一轮，但正在跑的一轮已按快照执行，
 * 中途换模型容易让用户误以为本轮已换）；已结束/等待决策时可以。
 */
internal fun canSwitchTaskModel(task: Task?): Boolean =
    task != null && task.status != "running"

/** 系统文件选择器返回的 Uri 对应的展示信息。 */
internal data class PickedAttachment(val name: String, val size: Long, val mime: String?)

/**
 * 未知长度的云文档按分块传输。在写入时检查实际大小，避免为探测文件大小重复下载。
 */
internal fun readPickedAttachment(resolver: ContentResolver, uri: Uri): PickedAttachment? {
    if (uri.scheme != "content" || uri.authority.isNullOrBlank()) return null
    var name: String? = null
    var size = -1L
    runCatching {
        resolver.query(
            uri,
            arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE),
            null,
            null,
            null,
        )?.use { cursor ->
            if (cursor.moveToFirst()) {
                val nameIndex = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (nameIndex >= 0 && !cursor.isNull(nameIndex)) {
                    name = cursor.getString(nameIndex)
                }
                val sizeIndex = cursor.getColumnIndex(OpenableColumns.SIZE)
                if (sizeIndex >= 0 && !cursor.isNull(sizeIndex)) {
                    size = cursor.getLong(sizeIndex)
                }
            }
        }
    }
    val displayName = name?.substringAfterLast('/')?.substringAfterLast('\\')?.trim()
        ?.takeIf { it.isNotBlank() } ?: "file"
    val mime = try {
        resolver.getType(uri)
    } catch (_: SecurityException) {
        return null
    } catch (_: RuntimeException) {
        null
    }
    return PickedAttachment(displayName, size, mime)
}


/**
 * 首次接入轮询时过滤旧缓冲：如果这批事件里已经出现某一轮 Run 的终态，
 * 说明它是上一次执行留下的（重进已结束的对话会整段重放），
 * 当实时事件播放会闪一下上一轮的思考与正文；只保留终态之后的新事件。
 */
internal fun dropStaleStreamEvents(events: List<TaskStreamEvent>): List<TaskStreamEvent> {
    val lastTerminal = events.indexOfLast {
        it.type == "run_status" || it.type == "run_finished" || it.type == "assistant_error"
    }
    return if (lastTerminal >= 0) events.drop(lastTerminal + 1) else events
}

/**
 * 实时气泡什么时候该收尾。
 *
 * 两条判据都会单独出现：
 *  - 任务已经到终态，但终态事件丢了/晚到 → 运行条会一直亮着；
 *  - 这条正文已经被落库成正式消息 → 流式气泡与历史气泡同时在场，同一段话显示两遍。
 * 两种情况都应收起 [TaskDetailUiState.stream] 里还在进行中的阶段；时间线本身保留事件顺序，
 * 最终正文由时间线末段与落库消息合成展示（见 V2ChatScreen），不会各画一遍。
 */
internal fun shouldSettleLiveBubble(
    finished: Boolean,
    messages: List<TaskMessage>,
    liveText: String,
): Boolean {
    if (finished) return true
    val live = liveText.trim()
    if (live.isEmpty()) return false
    val lastAssistant = messages.lastOrNull {
        it.role.lowercase() in setOf("assistant", "agent", "ai")
    } ?: return false
    val persisted = lastAssistant.content.trim()
    if (persisted.isEmpty()) return false
    // 完整相等是最常见的重复；流式正文只保留尾部 3000 字，长回复退化成「落库文本以实时文本结尾」
    return persisted == live || (live.length >= 80 && persisted.endsWith(live))
}


class TaskDetailViewModel(private val taskId: String) : FluxViewModel() {

    private var refreshJob: Job? = null
    private var pollingJob: Job? = null
    private var streamSource: EventSource? = null
    private var streamRetryJob: Job? = null
    private var streamPollJob: Job? = null
    private var workspaceRefreshJob: Job? = null
    private var visiblePages = 0
    private var visibleChats = 0
    private var streamEnabled = false
    /** 上次建立流时是否走云中转：重试要沿用同一传输方式，不能把轮询切成 SSE。 */
    private var streamRelay = false
    private var streamGeneration = 0
    private var lastStreamSeq = 0
    private val _state = MutableStateFlow(TaskDetailUiState())
    val state = _state.asStateFlow()

    /**
     * SSE 每条事件原来各起一个协程，落到 [applyStreamEvent] 的顺序无法保证：
     * assistant_delta 乱序会让正文错位，终态事件抢在前面又会让后到的 delta 把气泡重新点亮。
     * 统一进队列，由单个协程按到达顺序消费。
     */
    private val streamEvents = Channel<Pair<Int, TaskStreamEvent>>(Channel.UNLIMITED)

    /** 纯归约器：增量攒批、seq 去重、思考/工具状态、连接状态都在这里。 */
    private val streamReducer = TaskStreamReducer()
    private var streamDirty = false
    private var cancelledByUser = false
    private var draftStore: DraftStore? = null
    private var draftScope: DraftScope? = null

    init {
        refresh()
        viewModelScope.launch {
            for ((generation, event) in streamEvents) {
                if (streamEnabled && generation == streamGeneration) applyStreamEvent(event)
            }
        }
    }

    // 同一任务的详情、对话和审核在转场时可短暂重叠。最后一个页面离开才收回读取，
    // 不取消用户已经提交的写操作，也不在手机上重复启动远程任务。
    internal suspend fun observePage(chat: Boolean) {
        visiblePages++
        if (chat) visibleChats++
        try {
            startPolling()
            refresh(quiet = true)
            if (chat) startStream()
            awaitCancellation()
        } finally {
            if (chat && --visibleChats == 0) stopStream()
            if (--visiblePages == 0) {
                stopPolling()
                refreshJob?.cancel()
            }
        }
    }

    // 只在首个未刷新的增量到达时预约一帧。没有输出时不为历史会话启动定时器。
    private var flushJob: Job? = null

    private fun scheduleFlush() {
        if (flushJob?.isActive == true) return
        flushJob = viewModelScope.launch {
            delay(STREAM_BATCH_MS)
            if (streamDirty) {
                streamDirty = false
                applyStreamSnapshot(streamReducer.flush())
            }
        }
    }

    /** 把归约快照写进 UI 状态；只有这里会触发对话页重组。 */
    private fun applyStreamSnapshot(snapshot: StreamUiSnapshot) {
        _state.value = _state.value.copy(stream = snapshot)
    }

    fun startPolling() {
        if (pollingJob?.isActive == true) return
        pollingJob = viewModelScope.launch {
            while (kotlinx.coroutines.currentCoroutineContext().isActive) {
                delay(POLL_INTERVAL_MS)
                val status = _state.value.task?.status ?: continue
                if (status == "running" || status == "waiting_for_user_decision") {
                    refresh(quiet = true)
                }
            }
        }
    }

    /** 绑定按「账号 × 节点 × 任务」隔离的草稿持久化作用域。 */
    fun bindDraftScope(store: DraftStore, scope: DraftScope) {
        if (draftScope == scope && draftStore != null) return
        draftStore = store
        draftScope = scope
        val saved = store.load(scope)
        if (_state.value.draft.isEmpty() && _state.value.pendingAttachments.isEmpty()) {
            if (saved.text.isNotEmpty() || saved.attachments.isNotEmpty()) {
                _state.value = _state.value.copy(
                    draft = saved.text,
                    pendingAttachments = saved.attachments,
                )
            }
        }
    }

    private fun persistDraftState(draft: String, attachments: List<UploadedAttachment>) {
        val store = draftStore ?: return
        val scope = draftScope ?: return
        store.updateDraft(scope, draft, attachments)
    }

    fun onDraftChange(value: String) {
        _state.value = _state.value.copy(draft = value)
        persistDraftState(value, _state.value.pendingAttachments)
    }

    fun setInitialAttachments(files: List<UploadedAttachment>) {
        _state.value = _state.value.copy(pendingAttachments = files)
        persistDraftState(_state.value.draft, files)
    }

    fun dismissNotice() {
        _state.value = _state.value.withDismissedNotice()
    }

    /**
     * 选中文件后逐个上传；超过 5 个的部分跳过，单个超过 50MB 的文件也跳过并提示。
     * 上传中禁止发送由 [send] 与 UI 共同兜住。
     */
    fun addAttachments(uris: List<Uri>, resolver: ContentResolver) {
        if (uris.isEmpty() || _state.value.uploading) return
        val remaining = UploadedAttachment.MAX_FILES - _state.value.pendingAttachments.size
        if (remaining <= 0) {
            _state.value = _state.value.copy(error = "一条消息最多带 ${UploadedAttachment.MAX_FILES} 个附件")
            return
        }
        val accepted = uris.take(remaining)
        val ignored = uris.size - accepted.size
        viewModelScope.launch {
            _state.value = _state.value.copy(uploading = true, error = null)
            val problems = mutableListOf<String>()
            accepted.forEach { uri ->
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
                    val uploaded = api().uploadAttachment(
                        name = picked.name,
                        mime = picked.mime,
                        size = picked.size,
                    ) {
                        resolver.openInputStream(uri)
                            ?: throw FluxApiException("attachment_unreadable", "无法读取「${picked.name}」")
                    }
                    val updatedAttachments = _state.value.pendingAttachments + uploaded
                    _state.value = _state.value.copy(
                        pendingAttachments = updatedAttachments,
                    )
                    persistDraftState(_state.value.draft, updatedAttachments)
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    problems += readable(e)
                }
            }
            if (ignored > 0) {
                problems += "一条消息最多带 ${UploadedAttachment.MAX_FILES} 个附件，已忽略多选的 $ignored 个"
            }
            _state.value = _state.value.copy(
                uploading = false,
                error = problems.take(2).joinToString("；").takeIf { it.isNotBlank() },
            )
        }
    }

    /**
     * 设计稿当附件：先按设计稿 id 导出 SVG，再走同一条上传通道，不落地临时文件。
     */
    fun attachDesign(designId: String, name: String) {
        if (_state.value.uploading) return
        if (_state.value.pendingAttachments.size >= UploadedAttachment.MAX_FILES) {
            _state.value = _state.value.copy(error = "一条消息最多带 ${UploadedAttachment.MAX_FILES} 个附件")
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(uploading = true, error = null)
            try {
                val svg = api().exportDesignSvg(designId)
                val uploaded = api().uploadAttachment(
                    name = "${name.ifBlank { "design" }}.svg",
                    mime = "image/svg+xml",
                    size = svg.size.toLong(),
                ) { ByteArrayInputStream(svg) }
                val updatedAttachments = _state.value.pendingAttachments + uploaded
                _state.value = _state.value.copy(
                    pendingAttachments = updatedAttachments,
                )
                persistDraftState(_state.value.draft, updatedAttachments)
            } catch (e: Exception) {
                _state.value = _state.value.copy(error = readable(e))
            } finally {
                _state.value = _state.value.copy(uploading = false)
            }
        }
    }

    /**
     * 创作产物（文档 / 设计稿 / 页面）当附件：走服务端固定版本结构化导出，
     * 让聊天里的 Agent 准确读出文档章节、设计稿画板/图层/间距与页面版本。
     */
    fun attachCreation(artifact: Artifact, screenId: String? = null) {
        if (_state.value.uploading) return
        if (_state.value.pendingAttachments.size >= UploadedAttachment.MAX_FILES) {
            _state.value = _state.value.copy(error = "一条消息最多带 ${UploadedAttachment.MAX_FILES} 个附件")
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(uploading = true, error = null)
            try {
                val uploaded = api().uploadArtifactForChat(artifact.id, screenId = screenId)
                val updatedAttachments = _state.value.pendingAttachments + uploaded
                _state.value = _state.value.copy(pendingAttachments = updatedAttachments)
                persistDraftState(_state.value.draft, updatedAttachments)
            } catch (e: Exception) {
                _state.value = _state.value.copy(error = readable(e))
            } finally {
                _state.value = _state.value.copy(uploading = false)
            }
        }
    }

    /** 转发另一条对话的上下文作为附件，让当前对话的 Agent 能直接读取。 */
    fun attachForwardedTask(sourceTaskId: String) {
        if (_state.value.uploading) return
        if (_state.value.pendingAttachments.size >= UploadedAttachment.MAX_FILES) {
            _state.value = _state.value.copy(error = "一条消息最多带 ${UploadedAttachment.MAX_FILES} 个附件")
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(uploading = true, error = null)
            try {
                val uploaded = api().forwardTaskUpload(sourceTaskId)
                val updatedAttachments = _state.value.pendingAttachments + uploaded
                _state.value = _state.value.copy(pendingAttachments = updatedAttachments)
                persistDraftState(_state.value.draft, updatedAttachments)
            } catch (e: Exception) {
                _state.value = _state.value.copy(error = readable(e))
            } finally {
                _state.value = _state.value.copy(uploading = false)
            }
        }
    }

    fun removeAttachment(id: String) {
        val updated = _state.value.pendingAttachments.filterNot { it.id == id }
        _state.value = _state.value.copy(
            pendingAttachments = updated,
        )
        persistDraftState(_state.value.draft, updated)
    }

    fun continueInCurrentChat() {
        val before = _state.value.contextUsage ?: return
        if (_state.value.handoffBusy) return
        if (before.windowTokens <= 0) {
            _state.value = _state.value.copy(contextDismissedLevel = before.level)
            return
        }
        viewModelScope.launch {
            _state.value = _state.value.copy(handoffBusy = true)
            try {
                val after = api().compactTaskContext(taskId)
                val prefix = if (after.estimated) "预计" else ""
                _state.value = _state.value.copy(contextUsage = after,
                    contextDismissedLevel = null,
                    notice = if (after.usedTokens < before.usedTokens)
                        "下一轮输入$prefix ${before.usedTokens} → ${after.usedTokens} Token，原消息已保留"
                    else "没有可进一步压缩的历史，原消息已保留")
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(notice = e.message ?: "压缩失败，请重试")
            } finally {
                _state.value = _state.value.copy(handoffBusy = false)
            }
        }
    }

    /** 在源对话中获取交接引用。失败时保留当前页面。 */
    fun createHandoff(onReady: (TaskHandoff) -> Unit) {
        if (_state.value.handoffBusy) return
        viewModelScope.launch {
            _state.value = _state.value.copy(handoffBusy = true, error = null, notice = null)
            try {
                val handoff = api().createTaskHandoff(taskId)
                onReady(handoff)
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(notice = e.message ?: "暂时无法准备交接，请重试")
            } finally {
                _state.value = _state.value.copy(handoffBusy = false)
            }
        }
    }

    fun refresh(quiet: Boolean = false) {
        if (quiet && refreshJob?.isActive == true) return
        if (!quiet) refreshJob?.cancel()
        refreshJob = viewModelScope.launch {
            if (!quiet) _state.value = _state.value.copy(loading = _state.value.task == null)
            try {
                loadDetail()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                currentCoroutineContext().ensureActive()
                _state.value = _state.value.copy(loading = false, error = e.message ?: "加载失败")
            }
        }
    }

    // 必需请求失败只让本次刷新失败。异常在这个作用域汇总，再由外层保留旧内容并提示重试。
    private suspend fun loadDetail() = coroutineScope {
        val api = api()
        val task = api.getTask(taskId)
        if (task.id != taskId) throw FluxApiException("invalid_response", "响应与当前任务不符，请刷新后核对")
        val pending = async {
            if (task.origin == "chat" && task.modelSource != "flux") {
                runCatching { api.pending(taskId) }.getOrNull()
            } else null
        }
        val messagesDeferred = async { api.listMessages(taskId, limit = 60) }
        val changesDeferred = async { api.listChanges(taskId = taskId) }
        val contextDeferred = async {
            // 上下文占用是提醒用的锦上添花：取不到时保留上一次读数，不打断对话
            runCatching { api.getTaskContext(taskId) }.getOrNull()
        }
        val runDeferred = async {
            task.runId?.let { runId -> runCatching { api.getRun(runId) }.getOrNull() }
        }
        val runsDeferred = async {
            // 历史轮次的耗时与概览：取不到时不打断对话，先用实时轨迹顶上
            runCatching { api.listTaskRuns(taskId) }.getOrDefault(emptyList())
        }
        val finished = task.isFinished
        val queue = pending.await() ?: ConversationQueue()
        val messages = messagesDeferred.await()
        val changes = changesDeferred.await()
        val contextUsage = contextDeferred.await()
        val run = runDeferred.await()?.takeIf {
            it.runId == task.runId && (it.taskId == null || it.taskId == taskId)
        }
        val runs = runsDeferred.await().filter { it.taskId == taskId && it.runId.isNotBlank() }
        currentCoroutineContext().ensureActive()
        // 终态事件可能丢失或晚于这次刷新：只按事件收尾会留下常亮的运行条，
        // 以及「流式气泡 + 落库消息」两份同样的回复。这里以接口状态为准收尾。
        if (task.runId != _state.value.task?.runId && task.status == "running") cancelledByUser = false
        val snapshot = _state.value.stream
        val settleLive = shouldSettleLiveBubble(finished, messages, snapshot.liveText)
        // liveActive 已经为 false（例如 assistant_error / 手动停止后）但阶段里还留着
        // 部分正文：任务落定后同样要收尾，否则流式气泡会和落库消息同时挂着。
        val stream = if (settleLive && (snapshot.liveActive || snapshot.stages.isNotEmpty())) {
            Log.i(FLUX_STREAM_LOG_TAG, "refresh settles live bubble finished=$finished")
            val status = when {
                run?.timeoutKind != null -> "timeout"
                run?.finishReason == "truncated" -> "interrupted"
                else -> run?.status ?: task.status
            }
            streamReducer.settleFinished(status)
        } else if (!finished && task.status == "running" && !cancelledByUser && !snapshot.liveActive) {
            // 从主页切回正在运行中的对话：恢复流式活跃态，确保流式气泡与光标立刻可见
            streamReducer.resumeRunning()
        } else {
            snapshot
        }
        if (_state.value.cancelPendingVerify) {
            cancelledByUser = task.status == "cancelled" || task.status == "canceled"
        }
        val visible = queue.items.mapNotNull { it.clientMessageId }.toSet()
        _state.value = _state.value.copy(
            queue = queue, queuePreviews = recentDrafts.filterKeys { it in visible },
        ).withRefreshResult(
            task = task,
            messages = messages,
            changes = changes,
            contextUsage = contextUsage,
            run = run,
            runs = runs,
            // 时间线按事件顺序保留思考 / 中途正文 / 命令组 / 最终正文；
            // 最终正文由落库消息接在时间线末尾，不再整篇顶在前面重复一遍。
            stream = stream,
        )
    }

    fun stopPolling() {
        pollingJob?.cancel()
        pollingJob = null
    }

    /** 打开某一轮 Run 的执行详情：概览、思考过程、命令与输出都从轨迹接口读。 */
    fun openRunTrace(runId: String) {
        if (runId.isBlank()) return
        _state.value = _state.value.copy(traceRunId = runId, trace = null, traceLoading = true)
        viewModelScope.launch {
            try {
                val trace = api().getRunTrace(taskId, runId)
                if (_state.value.traceRunId == runId) {
                    _state.value = _state.value.copy(trace = trace, traceLoading = false)
                }
            } catch (e: FluxApiException) {
                if (_state.value.traceRunId == runId) {
                    _state.value = _state.value.copy(traceLoading = false, error = e.message)
                }
            } catch (e: Exception) {
                if (_state.value.traceRunId == runId) {
                    _state.value = _state.value.copy(
                        traceLoading = false,
                        error = e.message ?: "执行详情加载失败",
                    )
                }
            }
        }
    }

    fun closeRunTrace() {
        _state.value = _state.value.copy(traceRunId = null, trace = null, traceLoading = false)
    }

    /** 建立对话实时流；断线自动重连，并从最后收到的 seq 续传。 */
    private fun startStream() {
        if (streamEnabled || visibleChats == 0) return
        streamEnabled = true
        val generation = ++streamGeneration
        if (_state.value.task?.status == "running" && !cancelledByUser) {
            applyStreamSnapshot(streamReducer.resumeRunning())
        }
        viewModelScope.launch {
            // 账号云中转只做请求-响应，SSE 长连接根本到不了手机：
            // 中转模式（Terminal 页同理）改为轮询增量事件，直连才走长连接。
            val relay = runCatching { config().isRelay }.getOrDefault(false)
            if (!streamEnabled || generation != streamGeneration) return@launch
            streamRelay = relay
            Log.i(FLUX_STREAM_LOG_TAG, "start stream relay=$relay afterSeq=$lastStreamSeq")
            applyStreamSnapshot(streamReducer.onConnecting())
            if (relay) startStreamPolling() else connectStream()
        }
    }

    /**
     * 中转模式的实时来源：按 seq 增量拉取缓冲事件，逐条走 [applyStreamEvent]。
     * 有事件时快轮询保证逐字效果，空闲时降频，避免常驻请求打满云端通道。
     */
    private fun startStreamPolling() {
        if (streamPollJob?.isActive == true) return
        val hadPriorSeq = lastStreamSeq > 0
        streamPollJob = viewModelScope.launch {
            // 复用同一个 FluxApi：它自带连接池，250ms 快轮询不能每轮都新建客户端
            var client = runCatching { api() }.getOrNull()
            var firstPoll = true
            var failures = 0
            var announcedLive = false
            while (streamEnabled && isActive) {
                if (client == null) {
                    delay(reconnectDelayMs(failures))
                    client = runCatching { api() }.getOrNull()
                    continue
                }
                val fetched = try {
                    client.pollTaskEvents(taskId, afterSeq = lastStreamSeq)
                } catch (e: kotlinx.coroutines.CancellationException) {
                    throw e
                } catch (e: Exception) {
                    // 账号令牌可能刚过期：下一轮重新取配置（顺带续期）再试
                    client = null
                    failures++
                    announcedLive = false
                    val snapshot = streamReducer.onDisconnected()
                    applyStreamSnapshot(snapshot)
                    Log.w(
                        FLUX_STREAM_LOG_TAG,
                        "relay poll failed attempt=${snapshot.reconnectAttempt}: ${e.message}",
                    )
                    delay(reconnectDelayMs(failures))
                    continue
                }
                failures = 0
                if (!announcedLive) {
                    announcedLive = true
                    applyStreamSnapshot(streamReducer.onOpen())
                    if (!firstPoll) refresh()
                }
                // 仅首次冷进对话（lastStreamSeq==0）时过滤旧终态缓冲；
                // 从主页切回（hadPriorSeq=true）时所有 afterSeq 之后的事件都是增量，绝不丢弃。
                fetched.lastOrNull()?.let { lastStreamSeq = maxOf(lastStreamSeq, it.seq) }
                val events = if (firstPoll && !hadPriorSeq) dropStaleStreamEvents(fetched) else fetched
                firstPoll = false
                events.forEach { applyStreamEvent(it) }
                if (streamDirty) {
                    streamDirty = false
                    applyStreamSnapshot(streamReducer.flush())
                }
                if (!streamEnabled) break
                delay(if (fetched.isEmpty()) STREAM_POLL_IDLE_MS else STREAM_POLL_FAST_MS)
            }
        }
    }

    private fun connectStream() {
        if (!streamEnabled) return
        viewModelScope.launch {
            if (!streamEnabled) return@launch
            val generation = ++streamGeneration
            streamSource?.cancel()
            val api = runCatching { api() }.getOrNull()
            if (api == null) {
                handleStreamDrop(generation, "无法获取 API 配置")
                return@launch
            }
            // api() 是挂起调用：期间页面可能已经离开，这里再确认一次，避免留下孤儿连接
            if (!streamEnabled || generation != streamGeneration) return@launch
            streamSource = runCatching {
                api.openTaskStream(
                    taskId = taskId,
                    afterSeq = lastStreamSeq,
                    onOpen = {
                        viewModelScope.launch {
                            if (generation != streamGeneration) return@launch
                            val reconnecting = streamReducer.snapshot().reconnectAttempt > 0
                            applyStreamSnapshot(streamReducer.onOpen())
                            if (reconnecting) refresh()
                            Log.i(FLUX_STREAM_LOG_TAG, "stream connected afterSeq=$lastStreamSeq")
                        }
                    },
                    onEvent = { event -> streamEvents.trySend(generation to event) },
                    onFailure = { reason ->
                        viewModelScope.launch {
                            if (generation != streamGeneration) return@launch
                            streamSource = null
                            handleStreamDrop(generation, reason)
                        }
                    },
                    onClosed = {
                        viewModelScope.launch {
                            if (generation != streamGeneration) return@launch
                            streamSource = null
                            handleStreamDrop(generation, "连接已关闭")
                        }
                    },
                )
            }.onFailure { handleStreamDrop(generation, it.message ?: "连接失败") }.getOrNull()
        }
    }

    /**
     * 断线处理：保留已渲染的部分正文，按指数退避重连；
     * 连续失败超过上限才转成终态错误（UI 给「重试」），避免无限静默重试。
     */
    private fun handleStreamDrop(generation: Int, reason: String) {
        if (!streamEnabled || generation != streamGeneration) return
        if (streamRetryJob?.isActive == true) return
        val snapshot = streamReducer.onDisconnected()
        applyStreamSnapshot(snapshot)
        Log.w(
            FLUX_STREAM_LOG_TAG,
            "stream dropped attempt=${snapshot.reconnectAttempt} reason=$reason " +
                "partialChars=${snapshot.liveText.length}",
        )
        if (snapshot.reconnectAttempt > MAX_STREAM_ATTEMPTS) {
            Log.e(FLUX_STREAM_LOG_TAG, "stream gave up after ${snapshot.reconnectAttempt} attempts")
            // 标记为未启用：用户点「重试」或发下一条消息时还能重新建流，不会被 startStream 的幂等直接挡掉
            streamEnabled = false
            applyStreamSnapshot(streamReducer.onTerminal("实时连接失败，请重连查看任务结果"))
            refresh(quiet = true)
            return
        }
        scheduleStreamReconnect(snapshot.reconnectAttempt)
    }

    /** 离开对话页时断开实时流，避免常驻连接占着心跳；再次进入从上次 seq 续传。 */
    private fun stopStream() {
        streamEnabled = false
        flushJob?.cancel()
        streamDirty = false
        // 让已经在路上的回调失效，不会把旧连接的事件再写回状态
        streamGeneration++
        streamRetryJob?.cancel()
        streamRetryJob = null
        streamPollJob?.cancel()
        streamPollJob = null
        workspaceRefreshJob?.cancel()
        workspaceRefreshJob = null
        streamSource?.cancel()
        streamSource = null
        applyStreamSnapshot(streamReducer.stopStream())
        Log.i(FLUX_STREAM_LOG_TAG, "stream stopped lastSeq=$lastStreamSeq")
    }

    private fun scheduleStreamReconnect(attempt: Int) {
        if (!streamEnabled || streamRetryJob?.isActive == true) return
        val delayMs = reconnectDelayMs(attempt)
        Log.i(FLUX_STREAM_LOG_TAG, "reconnect in ${delayMs}ms attempt=$attempt")
        streamRetryJob = viewModelScope.launch {
            delay(delayMs)
            connectStream()
        }
    }

    /**
     * 手动重试：清掉错误、重置退避，立刻重连并重新拉一次消息。
     * 用于连接失败 / assistant_error 后的「重试」按钮。
     */
    fun retryStream() {
        if (visibleChats == 0) return
        Log.i(FLUX_STREAM_LOG_TAG, "manual stream retry enabled=$streamEnabled")
        streamRetryJob?.cancel()
        streamRetryJob = null
        streamGeneration++
        streamSource?.cancel()
        streamSource = null
        streamPollJob?.cancel()
        streamPollJob = null
        applyStreamSnapshot(streamReducer.retry())
        if (!streamEnabled) {
            streamEnabled = true
            val generation = streamGeneration
            viewModelScope.launch {
                val relay = runCatching { config().isRelay }.getOrDefault(false)
                if (!streamEnabled || generation != streamGeneration) return@launch
                streamRelay = relay
                if (relay) startStreamPolling() else connectStream()
            }
        } else if (streamRelay) {
            startStreamPolling()
        } else {
            connectStream()
        }
        refresh(quiet = true)
    }

    /**
     * 单条事件入口：增量交给归约器缓冲，结构事件立刻出快照并处理副作用。
     * 归约器按 seq 去重，重连时不会把已经渲染过的正文再追加一遍。
     */
    private fun applyStreamEvent(event: TaskStreamEvent) {
        if (event.seq > lastStreamSeq) lastStreamSeq = event.seq
        when (val outcome = streamReducer.apply(event)) {
            StreamApply.BUFFERED -> {
                streamDirty = true
                if (!streamRelay) scheduleFlush()
            }

            StreamApply.DUPLICATE -> {
                Log.w(
                    FLUX_STREAM_LOG_TAG,
                    "duplicate stream event seq=${event.seq} type=${event.type} ignored",
                )
            }

            StreamApply.IGNORED -> if (event.type == "pending_changed") {
                refresh()
            } else if (event.type == "workspace_changed") {
                // SSE 只提供变更状态提示；卡片的详情始终从经过验证的工作区接口读取。
                workspaceRefreshJob?.cancel()
                workspaceRefreshJob = viewModelScope.launch {
                    delay(150)
                    refresh()
                }
            }

            StreamApply.COMMITTED -> {
                streamDirty = false
                applyStreamSnapshot(streamReducer.snapshot())
                handleStreamSideEffect(event)
            }
        }
    }

    /** 与渲染无关的副作用：刷新历史、跨端 Agent 切换提示。 */
    private fun handleStreamSideEffect(event: TaskStreamEvent) {
        val current = _state.value
        when (event.type) {
            "assistant_message", "run_started", "run_status" -> refresh(quiet = true)
            // 结果事件在任务与消息写入后发布，避免之前尚在执行中的刷新覆盖终态。
            "pending_changed", "run_finished" -> refresh()
            "assistant_error" -> {
                val reason = streamString(event, "error").ifBlank { "回复中断" }
                Log.w(
                    FLUX_STREAM_LOG_TAG,
                    "assistant error keptChars=${current.stream.liveText.length} reason=$reason",
                )
            }

            // 多端同步：别的设备发起的 Agent 切换，在本端也要看到排队/生效/失败
            "agent_switch_queued" -> {
                val name = streamString(event, "to_agent")
                if (name.isNotBlank()) {
                    _state.value = current.copy(notice = "已排队：本轮结束后切换到「$name」")
                }
                refresh(quiet = true)
            }

            "agent_switched" -> {
                val name = streamString(event, "to_agent")
                _state.value = current.copy(
                    notice = if (name.isBlank()) {
                        "Agent 已切换，后续执行交给新 Agent"
                    } else {
                        "已切换到「$name」，新 Agent 已接手"
                    },
                )
                // 交接卡已落库：强制重拉一次，别让进行中的旧刷新把卡片漏掉
                refresh()
            }

            "agent_switch_failed" -> {
                val reason = streamString(event, "reason")
                _state.value = current.copy(
                    notice = if (reason.isBlank()) {
                        "排队的 Agent 切换未生效，仍由原 Agent 执行"
                    } else {
                        "Agent 切换未生效：$reason"
                    },
                )
                refresh(quiet = true)
            }
        }
    }

    private fun streamString(event: TaskStreamEvent, key: String): String =
        runCatching { event.data[key]?.jsonPrimitive?.contentOrNull.orEmpty() }
            .getOrDefault("")

    private var pendingAssistantSend: AssistantSend? = null

    private data class AssistantSend(
        val content: String,
        val attachments: List<String>,
        val id: String = UUID.randomUUID().toString(),
    )

    // The remote queue deliberately omits message text. Keep short, user-authored labels
    // only for this screen's workspace and lifetime. Never echo system assignment payloads.
    private val recentDrafts = linkedMapOf<String, String>()
    private var queueRetry: Pair<String, AssistantSend>? = null
    private var sendJob: Job? = null
    private var queueJob: Job? = null
    private val activeSendOperations = mutableSetOf<String>()
    private val cancelledSendOperations = mutableSetOf<String>()

    private fun finishSendOperation(operationId: String): Boolean {
        if (cancelledSendOperations.remove(operationId)) return false
        activeSendOperations.remove(operationId)
        _state.value = _state.value.copy(sending = activeSendOperations.isNotEmpty())
        return true
    }

    private fun restoreFailedDraft(
        content: String,
        attachments: List<UploadedAttachment>,
        error: String?,
    ) {
        val current = _state.value
        val restoredDraft = current.draft.ifEmpty { content }
        val restoredAttachments = current.pendingAttachments.ifEmpty { attachments }
        _state.value = current.copy(
            draft = restoredDraft,
            pendingAttachments = restoredAttachments,
            sendError = error ?: "发送结果未确认",
        )
        persistDraftState(restoredDraft, restoredAttachments)
    }

    fun enqueue(text: String, priority: Boolean) {
        val current = _state.value
        if (!current.queue.supported || current.uploading || current.busyAction != null) return
        val attachments = current.pendingAttachments
        val files = attachments.map { it.id }
        val mode = if (priority) "soft_priority" else "queue"
        val request = queueRetry?.takeIf { (previous, body) ->
            previous == mode && body.content == text && body.attachments == files
        }?.second ?: AssistantSend(text, files)
        queueRetry = mode to request
        recentDrafts[request.id] = text.lineSequence().firstOrNull { it.isNotBlank() }
            ?.take(96)?.trim() ?: "附件消息"
        while (recentDrafts.size > 32) recentDrafts.remove(recentDrafts.keys.first())
        val operationId = UUID.randomUUID().toString()
        activeSendOperations += operationId
        _state.value = current.withSendStarted()
        persistDraftState("", emptyList())
        val initialSend = sendJob
        val previousQueue = queueJob
        queueJob = viewModelScope.launch {
            initialSend?.join()
            previousQueue?.join()
            if (cancelledSendOperations.remove(operationId)) return@launch
            try {
                api().enqueue(taskId, text, files, request.id, mode)
                if (!finishSendOperation(operationId)) return@launch
                queueRetry = null
                refresh()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (!finishSendOperation(operationId)) return@launch
                restoreFailedDraft(text, attachments, e.message ?: "排队未确认")
                refresh()
            }
        }
    }

    fun changeQueue(seq: Long?, reviewed: ConversationQueue, reviewedRun: String?) {
        val current = _state.value
        val task = current.task?.takeIf { it.id == taskId } ?: return
        if (task.runId != reviewedRun || reviewed != current.queue) {
            _state.value = current.copy(notice = "队列已变化，请重新查看")
            return
        }
        if (!reviewed.supported || current.busyAction != null || current.sending || current.stoppingRunId != null) return
        if (!reviewed.canChange(seq, task)) return
        _state.value = current.copy(busyAction = "queue-edit", notice = null, error = null)
        viewModelScope.launch {
            val result = try {
                val service = api()
                service.changeReviewedQueue(task, reviewed, seq) {
                    val latest = _state.value
                    latest.queue == reviewed && latest.task?.id == taskId && latest.task.runId == reviewedRun
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                "队列结果待确认，请刷新查看"
            }
            currentCoroutineContext().ensureActive()
            _state.value = _state.value.copy(busyAction = null, notice = result)
            refresh()
        }
    }

    fun send() {
        val current = _state.value
        val content = current.draft.trim()
        val attachments = current.pendingAttachments
        val attachmentIds = attachments.map { it.id }
        if (current.busyAction != null || current.uploading) return
        if (content.isEmpty() && attachmentIds.isEmpty()) return
        val assistantSend = if (current.task?.origin == "assistant" || current.task?.isFinished == true) {
            pendingAssistantSend?.takeIf { it.content == content && it.attachments == attachmentIds }
                ?: AssistantSend(content, attachmentIds).also { pendingAssistantSend = it }
        } else {
            null
        }
        val operationId = UUID.randomUUID().toString()
        activeSendOperations += operationId
        _state.value = current.withSendStarted()
        persistDraftState("", emptyList())
        sendJob = viewModelScope.launch {
            // 新的一轮：上一轮的思考/命令过程清掉（连接与 seq 水位保留）。
            cancelledByUser = false
            applyStreamSnapshot(streamReducer.resetActivity())
            try {
                val api = api()
                // 已结束的对话：新消息走续跑，重开任务并起新一轮 Agent Run；
                // 进行中的对话：仍走追加消息由助手回话。
                val outcome = if (current.task?.isFinished == true && current.task.origin != "assistant") {
                    api.continueTask(taskId, content, attachmentIds, task = current.task, messageId = requireNotNull(assistantSend).id)
                } else {
                    check(current.task?.modelSource != "flux") { "本轮结束后再发" }
                    api.sendMessage(taskId, content, attachmentIds, assistantSend?.id)
                }
                if (!finishSendOperation(operationId)) return@launch
                pendingAssistantSend = null
                _state.value = _state.value.copy(
                    task = outcome.task,
                    messages = (_state.value.messages + outcome.messages).distinctBy { it.id },
                )
                // 拉一次全量历史：既补齐上下文，也避免终态/续跑后的状态漂移。
                refresh()
                // 上次连接重试耗尽后流是停的：新一轮消息发出时顺手把实时流重新建起来
                if (!streamEnabled) startStream()
            } catch (e: CancellationException) {
                throw e
            } catch (e: FluxApiException) {
                if (!finishSendOperation(operationId)) return@launch
                restoreFailedDraft(content, attachments, e.message)
            } catch (e: Exception) {
                if (!finishSendOperation(operationId)) return@launch
                restoreFailedDraft(content, attachments, e.message)
            }
        }
    }

    /** 用已回滚的失败证据续跑原任务，同时保留输入框和待发附件。 */
    fun repairProposal(changeId: String) {
        val current = _state.value
        val task = current.task ?: return
        if (!task.isFinished || task.origin == "assistant" || current.stream.liveActive) return
        if (current.changes.none {
                it.id == changeId && it.taskId == taskId &&
                    it.projectId == task.projectId &&
                    it.status == "failed" && it.verification?.rollback == "restored"
            }
        ) return

        runAction("repair-proposal") { api ->
            cancelledByUser = false
            applyStreamSnapshot(streamReducer.resetActivity())
            val outcome = api.continueTask(taskId, "", failedChangeId = changeId, task = _state.value.task, messageId = UUID.randomUUID().toString())
            _state.value = _state.value.copy(
                task = outcome.task,
                messages = (_state.value.messages + outcome.messages).distinctBy { it.id },
            )
            if (!streamEnabled) startStream()
        }
    }

    fun start() = runAction("start") { api ->
        val outcome = api.startTask(taskId)
        cancelledByUser = false
        applyStreamSnapshot(streamReducer.startRun())
        _state.value = _state.value.copy(
            task = outcome.task,
            // 不再弹「已开始执行」提示：过程看执行轨迹，结果看下面的答复与变更列表
            notice = null,
        )
        // 上一轮把重连次数用尽后流是停的：手动开始时一并恢复实时流
        if (!streamEnabled) startStream()
    }

    /**
     * 停止本轮：
     * - 点击后仅显示「正在停止」，不提前把流标记为已取消；
     * - 服务端确认后才将流收尾为已停止；
     * - 断网/超时时复位防重入标志并显示「停止结果待确认」，恢复连接回查若仍在运行可再次点击停止。
     */
    fun cancel() {
        val current = _state.value
        if (current.busyAction != null || current.stoppingRunId != null) {
            Log.i(FLUX_STREAM_LOG_TAG, "cancel ignored: already in flight")
            return
        }
        if (cancelledByUser && !current.cancelPendingVerify) {
            Log.i(FLUX_STREAM_LOG_TAG, "cancel ignored: already confirmed cancelled")
            return
        }
        // 先同步占位再起协程：两次点击落在同一帧时第二次也进不来
        cancelledSendOperations += activeSendOperations
        activeSendOperations.clear()
        _state.value = current.copy(sending = false).withCancelStarted()
        viewModelScope.launch {
            Log.i(
                FLUX_STREAM_LOG_TAG,
                "cancel requested keptChars=${_state.value.stream.liveText.length}",
            )
            try {
                val task = api().cancelTask(taskId)
                currentCoroutineContext().ensureActive()
                val latest = _state.value
                if (task.id != taskId || latest.task?.runId != current.task?.runId ||
                    (current.task?.runId != null && task.runId != current.task.runId)
                ) {
                    _state.value = latest.withCancelFailed()
                } else {
                    cancelledByUser = task.status == "cancelled" || task.status == "canceled"
                    if (cancelledByUser) applyStreamSnapshot(streamReducer.markCancelled())
                    _state.value = _state.value.withCancelConfirmed(task)
                }
                refresh()
            } catch (e: CancellationException) {
                throw e
            } catch (e: FluxApiException) {
                cancelledByUser = false
                _state.value = _state.value.copy(
                    busyAction = null,
                    cancelPendingVerify = true,
                    notice = null,
                    error = e.message,
                )
            } catch (e: Exception) {
                cancelledByUser = false
                _state.value = _state.value.withCancelFailed()
            }
        }
    }

    /** Only this task, or a child explicitly created by this assistant, may be targeted.
     * References, quotes, links and IDs present only in model text never qualify. */
    private fun isCurrentTarget(target: RunTarget): Boolean {
        val current = _state.value
        val parent = current.task?.takeIf { it.id == taskId } ?: return false
        if (target.taskId == taskId) return target == RunTarget.running(parent)
        if (parent.origin != "assistant") return false
        return current.messages.any { message ->
            if (message.taskId != taskId || message.role != "assistant" || message.kind != "text") return@any false
            val payload = message.payload as? JsonObject
            val child = payload?.get("delegated_task") as? JsonObject
            (child?.get("task_id") as? JsonPrimitive)?.contentOrNull == target.taskId
        }
    }

    internal fun stopReviewed(target: RunTarget, refreshList: () -> Unit = {}) {
        val current = _state.value
        if (current.stoppingRunId != null || current.busyAction != null) return
        if (!isCurrentTarget(target)) {
            _state.value = current.copy(notice = StopResult.CHANGED.label)
            refresh()
            return
        }
        val own = target.taskId == taskId
        // An assistant can keep chatting while its child stops. A second stop can't race the first.
        _state.value = current.copy(
            stoppingRunId = target.runId, busyAction = if (own) "interrupt" else null, notice = null, error = null,
        )
        viewModelScope.launch {
            val result = try {
                api().stopReviewedRun(target) { isCurrentTarget(target) }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                StopResult.NOT_SENT
            }
            currentCoroutineContext().ensureActive()
            val latest = _state.value
            val same = own && target.matches(latest.task)
            val next = if (same && result == StopResult.STOPPED &&
                (latest.stream.runId.isBlank() || latest.stream.runId == target.runId)
            ) {
                cancelledByUser = true
                streamReducer.markCancelled()
            } else latest.stream
            _state.value = latest.copy(
                stoppingRunId = null,
                busyAction = if (own && latest.busyAction == "interrupt") null else latest.busyAction,
                stream = next,
                notice = when {
                    !own -> "委派任务 · " + result.label
                    same -> result.label
                    else -> "上一轮 · " + result.label
                },
            )
            // Retire any pre-stop read. A response is never proof that the next turn was cancelled.
            refresh()
            refreshList()
        }
    }

    fun interruptRun(displayedRun: String?) {
        if (displayedRun == null) return
        stopReviewed(RunTarget(taskId, displayedRun))
    }

    /** 对话页切换执行 Agent：历史消息保留；执行中只排队，本轮结束后自动生效。 */
    fun switchAgent(agentId: String) = runAction("switch-agent") { api ->
        val task = api.setTaskAgent(taskId, agentId)
        val queued = task.pendingAgentId == agentId
        _state.value = _state.value.copy(
            task = task,
            notice = if (queued) {
                "已排队：本轮结束后自动切换 Agent，当前这一轮仍由原 Agent 跑完"
            } else {
                "已切换 Agent，后续执行交给新 Agent"
            },
        )
        // 立即生效会落一张交接卡：刷新一次把它带进对话
        if (!queued) refresh(quiet = true)
    }

    /** 对话页切换模型：必须是当前 Agent 支持的模型，后续 Run 用它执行；keyId 非空表示来自密钥库。 */
    fun switchModel(
        model: String,
        keyId: String? = null,
        builtin: top.qiuli55.flux.mobile.data.BuiltinOffer? = null,
        useNormalMode: Boolean = false,
    ) = runAction("switch-model") { api ->
        builtin?.let(BuiltinPolicy::check)
        val current = _state.value.task
        val changeMode = useNormalMode && builtin != null && current?.permissionMode != "normal"
        val modeTask = if (changeMode) api.setTaskPermissionMode(taskId, "normal") else current
        if (changeMode) _state.value = _state.value.copy(task = modeTask)
        val task = api.setTaskModel(taskId, model, keyId, builtin, modeTask?.selectionRevision)
        // 较早发起的刷新可能读到旧来源，切换成功后只接收新请求的数据。
        refreshJob?.cancel()
        _state.value = _state.value.copy(
            task = task,
            notice = if (changeMode) "已切换到正常模式并选择模型：$model" else "已切换模型：$model",
        )
    }

    /** 切换对话权限模式：只影响后续消息，正在跑的一轮按原模式跑完。 */
    fun setPermissionMode(mode: String) = runAction("permission-mode") { api ->
        val task = api.setTaskPermissionMode(taskId, mode)
        val label = when (mode) {
            "plan" -> "Plan（只读 + 计划文档）"
            "full" -> "完全访问（跳过逐步审批）"
            "unattended" -> "免审核（无人值守，全部自动放行）"
            else -> "正常模式（高风险命令才问）"
        }
        _state.value = _state.value.copy(task = task, notice = "已切换为$label，下一轮生效")
    }

    fun submitChoice(reviewed: Decision, option: String?) =
        writeDecision(reviewed.id.orEmpty(), option, reject = option == null, reviewed = reviewed)

    fun chooseDecision(decisionId: String, option: String?, reject: Boolean) =
        writeDecision(decisionId, option, reject, reviewed = null)

    private fun writeDecision(
        decisionId: String,
        option: String?,
        reject: Boolean,
        reviewed: Decision?,
    ) = runAction("decision") { api ->
        val before = _state.value.task
        if (!before.canAnswerDecision(taskId, decisionId) ||
            (reviewed != null && !before.canSubmitChoice(taskId, reviewed, option))
        ) {
            _state.value = _state.value.copy(notice = "审批已更新，请核对最新请求")
            return@runAction
        }
        val task = api.chooseDecision(
            taskId = taskId,
            decisionId = decisionId,
            action = if (reject) "reject" else "choose",
            option = option,
            note = null,
        )
        currentCoroutineContext().ensureActive()
        refreshJob?.cancel()
        refreshJob = null
        val current = _state.value
        // A newer decision may already have arrived on the stream during the request.
        if (current.task.canAnswerDecision(taskId, decisionId)) {
            _state.value = current.copy(task = task, notice = if (reject) "已拒绝全部候选方案" else "已提交你的选择")
        }
    }

    /**
     * 安全输入卡片：把密钥一次性交给后端密钥库。
     *
     * 明文不进消息表也不回显，成功后刷新让卡片切成「已安全存储」。
     */
    fun submitSecureInput(messageId: String, value: String) {
        if (_state.value.busyAction != null || _state.value.sending) return
        if (value.isBlank()) return
        viewModelScope.launch {
            _state.value = _state.value.copy(busyAction = "secure-input", error = null, notice = null)
            try {
                val outcome = api().submitSecureInput(taskId, messageId, value)
                _state.value = _state.value.copy(
                    busyAction = null,
                    task = outcome.task,
                    messages = (_state.value.messages + outcome.message).distinctBy { it.id },
                    notice = "已安全存储，密钥不会出现在对话里",
                )
                refresh(quiet = true)
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(busyAction = null, error = e.message)
            } catch (e: Exception) {
                _state.value = _state.value.copy(busyAction = null, error = e.message ?: "保存失败")
            }
        }
    }

    fun acceptChange(changeId: String) = changeAction(changeId, "accept") { api -> api.acceptChanges(listOf(changeId)) }
    fun applyChange(changeId: String) = changeAction(changeId, "apply") { api -> api.applyChanges(listOf(changeId)) }
    fun rejectChange(changeId: String) = changeAction(changeId, "reject") { api -> api.rejectChanges(listOf(changeId), reason = null) }
    fun rollbackChange(changeId: String) = changeAction(changeId, "rollback") { api -> listOf(api.rollbackChange(changeId)) }

    /** 变更列表页的一次性批准：只处理当前所有待审核提案。 */
    fun acceptAllChanges() = bulkChangeAction("accept") { api, ids -> api.acceptChanges(ids) }

    /** 变更列表页的一次性拒绝：只处理当前所有待审核提案。 */
    fun rejectAllChanges() = bulkChangeAction("reject") { api, ids -> api.rejectChanges(ids, reason = null) }

    private fun bulkChangeAction(action: String, block: suspend (FluxApi, List<String>) -> List<Change>) {
        val ids = _state.value.changes.filter { it.status == "pending" }.map { it.id }
        if (ids.isEmpty() || _state.value.busyAction != null) return
        viewModelScope.launch {
            _state.value = _state.value.copy(busyAction = "$action:all", error = null, notice = null)
            try {
                block(api(), ids)
                val fresh = api().listChanges(taskId = taskId)
                _state.value = _state.value.copy(
                    busyAction = null,
                    changes = fresh,
                    notice = if (action == "accept") {
                        "已批准 ${ids.size} 条提案（还需逐条应用才会落盘）"
                    } else {
                        "已拒绝 ${ids.size} 条提案"
                    },
                )
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(busyAction = null, error = e.message)
            } catch (e: Exception) {
                _state.value = _state.value.copy(busyAction = null, error = e.message ?: "操作失败")
            }
        }
    }

    private fun changeAction(changeId: String, action: String, block: suspend (FluxApi) -> List<Change>) {
        if (_state.value.busyAction != null) return
        viewModelScope.launch {
            _state.value = _state.value.copy(
                busyAction = "$action:$changeId",
                pendingVerifyChangeId = null,
                error = null,
                notice = null,
            )
            try {
                block(api())
                val fresh = api().listChanges(taskId = taskId)
                val target = fresh.firstOrNull { it.id == changeId }
                val outcome = target?.let { formatChangeOutcome(it) }
                _state.value = _state.value.copy(
                    busyAction = null,
                    pendingVerifyChangeId = null,
                    changes = fresh,
                    error = if (outcome?.second == true) outcome.first else null,
                    notice = if (outcome != null && !outcome.second) outcome.first else noticeFor(action, changeId, fresh),
                )
            } catch (e: CancellationException) {
                throw e
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(busyAction = null, error = e.message)
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    busyAction = null,
                    pendingVerifyChangeId = changeId,
                    error = "结果待确认",
                )
            }
        }
    }

    private fun noticeFor(action: String, changeId: String, fresh: List<Change>): String {
        val change = fresh.firstOrNull { it.id == changeId }
        if (change != null) return formatChangeOutcome(change).first
        return when (action) {
            "accept" -> "已批准"
            "apply" -> "已落盘"
            "reject" -> "已拒绝"
            else -> "已回滚"
        }
    }

    private fun runAction(action: String, block: suspend (FluxApi) -> Unit) {
        if (_state.value.busyAction != null || _state.value.sending) return
        _state.value = _state.value.copy(busyAction = action, error = null, notice = null)
        viewModelScope.launch {
            try {
                val service = api()
                currentCoroutineContext().ensureActive()
                block(service)
                currentCoroutineContext().ensureActive()
                _state.value = _state.value.copy(busyAction = null)
                refresh(quiet = true)
            } catch (e: CancellationException) {
                _state.value = _state.value.copy(busyAction = null)
                throw e
            } catch (e: Exception) {
                if (action == "decision") {
                    // A conflict or lost response needs a fresh read, never a second write.
                    refreshJob?.cancel()
                    refreshJob = null
                    val detail = if (e is FluxApiException) e.message else "暂时无法确认审批结果，请刷新后核对"
                    _state.value = _state.value.copy(busyAction = null, notice = detail)
                    refresh(quiet = true)
                } else {
                    _state.value = _state.value.copy(busyAction = null, error = e.message ?: "操作失败")
                }
            }
        }
    }

    override fun onCleared() {
        streamEnabled = false
        streamEvents.close()
        streamRetryJob?.cancel()
        streamRetryJob = null
        streamPollJob?.cancel()
        streamPollJob = null
        streamSource?.cancel()
        streamSource = null
        stopPolling()
        refreshJob?.cancel()
        refreshJob = null
        super.onCleared()
    }

    companion object {
        private const val POLL_INTERVAL_MS = 3000L
        /** 增量合并窗口：约 30fps，token 再快也只重组一次/帧。 */
        private const val STREAM_BATCH_MS = 33L
        /** 连续重连失败上限：超过后转终态错误，由用户点「重试」。 */
        private const val MAX_STREAM_ATTEMPTS = 6
        /** 中转模式轮询间隔：有增量时快回合保证逐字效果，空闲时降频省请求。 */
        private const val STREAM_POLL_FAST_MS = 250L
        private const val STREAM_POLL_IDLE_MS = 1500L
    }
}
