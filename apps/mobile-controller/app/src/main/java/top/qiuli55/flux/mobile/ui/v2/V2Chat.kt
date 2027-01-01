package top.qiuli55.flux.mobile.ui.v2

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.net.Uri
import android.os.SystemClock
import android.util.Log
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.activity.compose.LocalOnBackPressedDispatcherOwner
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.interaction.DragInteraction
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.ArrowUpward
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.Dashboard
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.DesignServices
import androidx.compose.material.icons.outlined.Devices
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.material.icons.outlined.FormatQuote
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material.icons.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.Forum
import androidx.compose.material.icons.outlined.SelectAll
import androidx.compose.material.icons.automirrored.outlined.Undo
import androidx.compose.material.icons.automirrored.outlined.VolumeUp
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.MoreHoriz
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.PhotoCamera
import androidx.compose.material.icons.outlined.Refresh
import androidx.compose.material.icons.outlined.Security
import androidx.compose.material.icons.outlined.ShowChart
import androidx.compose.material.icons.outlined.SwapHoriz
import androidx.compose.material.icons.outlined.SmartToy
import androidx.compose.material.icons.outlined.Timer
import androidx.compose.material.icons.outlined.Tune
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.material.icons.outlined.VpnKey
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.data.Artifact
import top.qiuli55.flux.mobile.data.Decision
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.TaskHandoff
import top.qiuli55.flux.mobile.data.DesignSummary
import top.qiuli55.flux.mobile.data.TaskContextUsage
import top.qiuli55.flux.mobile.data.TaskRunSummary
import top.qiuli55.flux.mobile.data.UploadedAttachment
import top.qiuli55.flux.mobile.ui.aui.AuiThinkingLoader
import top.qiuli55.flux.mobile.ui.aui.AuiThinkingSize
import top.qiuli55.flux.mobile.ui.aui.AuiThinkingVariant
import java.io.File
import java.util.Locale

/** 设置页决定的执行中消息调度方式；默认按发送顺序排队。 */
internal val LocalSoftQueueInterrupt = compositionLocalOf { false }

/** 对话页运行态：会话、Agent、模型都由当前设备配置推导。 */
data class V2ChatState(
    val conversationId: String?,
    val title: String,
    val device: String,
    val agentId: String,
    val model: String,
    /** 模型来自哪条 key 库条目；null = 原生模型。 */
    val modelKeyId: String? = null,
    val builtin: top.qiuli55.flux.mobile.data.BuiltinOffer? = null,
    /** 新建任务时的决策方式：auto = AI 自己定，manual = 停下来问我。 */
    val decisionMode: String = "auto",
    /** 对话权限模式：plan = 只读 + 计划文档；normal = 高风险命令才问；full = 跳过逐步审批。 */
    val permissionMode: String = "normal",
    val permissionModes: List<String> = emptyList(),
    val handoff: TaskHandoff? = null,
    /** 助理对话：首页列表不显示，标题栏提供「助理进度」入口。 */
    val isAssistant: Boolean = false,
)

/** 对话页的测试 tag：自动跟随 / 回到最新 的交互回归测试靠它定位列表。 */
internal object V2ChatTags {
    const val MESSAGE_LIST = "v2_chat_message_list"
}

// A single, in-memory undo boundary. Never keep a separate transcript or an edit history.
private class DictatedTail(val originalLength: Int, val resultingLength: Int)

@Composable
internal fun V2ChatScreen(
    chat: V2ChatState,
    messages: List<V2Message>,
    extraTop: androidx.compose.ui.unit.Dp,
    showBack: Boolean = true,
    onBack: () -> Unit,
    onDelete: () -> Unit,
    onOpenAgentPicker: () -> Unit,
    onSend: (String) -> Unit,
    /** 已上传、等待随下一条消息发送的附件。 */
    attachments: List<UploadedAttachment> = emptyList(),
    /** 附件正在上传：输入区显示「上传中…」，发送按钮禁用。 */
    uploading: Boolean = false,
    onAddAttachments: (List<Uri>) -> Unit = {},
    onRemoveAttachment: (String) -> Unit = {},
    /** 「+」菜单里的设计稿来源：null 表示不提供该入口。 */
    designOptions: List<DesignSummary>? = null,
    designsLoading: Boolean = false,
    /** 打开设计稿选择面板前刷新一次列表。 */
    onRequestDesigns: () -> Unit = {},
    onPickDesign: (DesignSummary) -> Unit = {},
    /** 「+」菜单里的「创作」来源（文档 / 设计稿 / 页面）。 */
    creationOptions: List<Artifact>? = null,
    creationsLoading: Boolean = false,
    onRequestCreations: () -> Unit = {},
    onPickCreation: (Artifact) -> Unit = {},
    /** 「+」菜单里的「转发对话」来源：选择后把该对话上下文发给当前对话。 */
    forwardTaskOptions: List<Task>? = null,
    onPickForwardTask: (Task) -> Unit = {},
    /** 首条消息发出后等待 Agent 回复。 */
    sending: Boolean = false,
    sendBlocked: Boolean = false,
    /** 本轮实时流：正文、思考、工具步骤、连接状态（纯快照，最多 ~30fps 更新一次）。 */
    stream: StreamUiSnapshot = StreamUiSnapshot(),
    /** 终态错误后的「重试」：重连实时流，不清掉已经生成的正文。 */
    onRetryStream: () -> Unit = {},
    /** run_id → 该轮的耗时与概览：历史答案气泡上方的「任务耗时」入口用。 */
    runSummaries: Map<String, TaskRunSummary> = emptyMap(),
    currentRunId: String? = null,
    /** 打开某一轮的执行详情（概览 / 思考过程 / 命令输出）。 */
    onOpenRunTrace: (String) -> Unit = {},
    /** 对话尚未加载出来：暂时不允许发送。 */
    locked: Boolean = false,
    /** 真实任务对话没有「删除会话」接口，隐藏该按钮。 */
    showDelete: Boolean = true,
    /** 能不能切换执行 Agent（执行中也可以：排队到本轮结束后生效）。 */
    canSwitchAgent: Boolean = true,
    /** 能不能切换模型（执行中不行）。 */
    canSwitchModel: Boolean = true,
    /** 已排队的切换目标 id / 展示名：标题栏与下拉里标出「本轮结束后切换」。 */
    pendingAgentId: String? = null,
    pendingAgentLabel: String? = null,
    notice: String? = null,
    /**
     * 本轮真正的发送失败（例如网络错误）。
     * 与 [notice] 分开：任务已取消 / 已切换模型这类状态提示不代表消息没发出去，
     * 不能用来决定草稿是否保留。
     */
    sendError: String? = null,
    /** 关掉会话内提示条（上下文/审批类提示可手动收起）。 */
    onDismissNotice: () -> Unit = {},
    /** 首次加载失败时只重读当前任务，不重发草稿或审批。 */
    onRetryLoad: (() -> Unit)? = null,
    suggestions: List<String> = demoChatSuggestions,
    /** 真实任务对话没有「从某设备接续」这一层，隐藏那条横幅。 */
    showHandoff: Boolean = true,
    /** 新建对话时切换任务级决策方式（auto / manual）。 */
    onDecisionModeChange: (String) -> Unit = {},
    /** 非空时点击 Agent 名称展开的是就地下拉栏（任务对话切换执行 Agent）。 */
    agentOptions: List<V2AgentOption> = emptyList(),
    onSwitchAgent: (String) -> Unit = {},
    /** 当前 Agent 支持的模型；非空时 Agent 名下提供模型下拉。 */
    modelOptions: List<V2ModelOption> = emptyList(),
    onSwitchModel: (V2ModelOption) -> Unit = {},
    /** 用户确认权限模式变更后，一次性切到正常模式并选择内置模型。 */
    onSwitchBuiltinModel: (V2ModelOption) -> Unit = onSwitchModel,
    onRefreshModels: () -> Unit = {},
    onOpenModels: () -> Unit = {},
    /** 上下文占用：真实任务对话才有；新建对话传 null，不显示占用条。 */
    contextUsage: TaskContextUsage? = null,
    /** 「上下文快满」提示条是否可见（页面按等级与用户是否选择继续计算）。 */
    contextPromptVisible: Boolean = false,
    onContinueContext: () -> Unit = {},
    onStartNewWithSummary: () -> Unit = {},
    handoffBusy: Boolean = false,
    /** 对话里的链接：交给 App 内嵌浏览器打开，不走外部浏览器。 */
    onOpenUrl: (String) -> Unit = {},
    /** 设计稿卡片：点开进入原生画布预览。 */
    onOpenDesign: (String) -> Unit = {},
    /** 已发布的页面 / 文档卡片：点开进入产物详情。 */
    onOpenArtifact: (String) -> Unit = {},
    /** 切换对话权限模式（plan / normal / full）；只影响后续消息。 */
    onPermissionModeChange: (String) -> Unit = {},
    /** 审批卡：允许本次执行 / 拒绝本次执行。 */
    onAllowApproval: (String) -> Unit = {},
    onDenyApproval: (String) -> Unit = {},
    pendingChoice: Decision? = null,
    onChoose: ((Decision, String?) -> Unit)? = null,
    /** 下拉刷新：真实任务对话 = 重新拉取任务与消息；null 时不启用该手势。 */
    onRefresh: (suspend () -> Unit)? = null,
    /** 任务正在执行：输入区主按钮就地变成停止。 */
    queue: top.qiuli55.flux.mobile.data.ConversationQueue = top.qiuli55.flux.mobile.data.ConversationQueue(),
    onEnqueue: (String, Boolean) -> Unit = { _, _ -> },
    onChangeQueue: (Long?) -> Unit = {},
    work: ConversationWork? = null,
    workBusy: Boolean = false,
    stoppingRunId: String? = null,
    onRefreshWork: () -> Unit = {},
    onStopRun: (top.qiuli55.flux.mobile.data.RunTarget) -> Unit = {},
    taskRunning: Boolean = false,
    /** 停止请求已发出、等服务端确认。 */
    stopping: Boolean = false,
    onStopTask: () -> Unit = {},
    /** 审批请求正在提交：底部审核条的按钮临时禁用。 */
    approvalBusy: Boolean = false,
    /** 安全输入卡片：把密钥交给后端密钥库（明文只出现在这一次请求里）。 */
    onSubmitSecureInput: (messageId: String, value: String) -> Unit = { _, _ -> },
    /** 安全输入正在提交：保存按钮临时禁用。 */
    secureInputBusy: Boolean = false,
    /** 助理对话标题栏的「助理进度」入口；null 表示不显示。 */
    onOpenAssistantBoard: (() -> Unit)? = null,
    /** 标题栏副标题：任务状态 + 最近一条消息时间；为空时显示设备名。 */
    headerStatus: String? = null,
    /** 待审核的文件改动；count = 0 时不显示「去审核」卡片。 */
    pendingChangeCount: Int = 0,
    pendingChangeAdded: Int = 0,
    pendingChangeRemoved: Int = 0,
    /** 打开文件改动页（待审核卡片的「去审核」）。 */
    onOpenChanges: (() -> Unit)? = null,
    proposalCards: List<ProposalResultCardData> = emptyList(),
    onRepairProposal: ((String) -> Unit)? = null,
    repairingProposal: Boolean = false,
    /** 消息列表状态：测试可注入；生产环境用内部 remember 的默认值。 */
    listState: LazyListState = rememberLazyListState(),
    initialMessage: String? = null,
    onInitialMessageSent: () -> Unit = {},
    onOpenAssistantSettings: (() -> Unit)? = null,
    onOpenDelegatedTask: (String) -> Unit = {},
    onOpenConversationSource: (String) -> Unit = {},
    /** 草稿作用域键（账号 × 节点 × 任务）：切换账号/设备时重置输入与草稿，不串号。 */
    draftScopeKey: String? = null,
    initialDraft: String = "",
    onDraftChange: ((String) -> Unit)? = null,
) {
    val agent = agentOptions.firstOrNull { it.agent.id == chat.agentId }?.agent ?: demoAgent(chat.agentId)
    val authorName = if (chat.isAssistant) "助理" else agentDisplayName(agent.name)
    // 草稿跨配置变更/低内存重建保留：按账号/节点/任务作用域隔离，切换账号不串号。
    val effectiveDraftKey = draftScopeKey ?: chat.conversationId
    var input by rememberSaveable(effectiveDraftKey) { mutableStateOf(initialDraft) }
    val inbox = LocalDraftInbox.current
    var spokenTail by remember(effectiveDraftKey, chat.conversationId, locked, inbox?.routeToken, inbox?.pending) {
        mutableStateOf<DictatedTail?>(null)
    }
    LaunchedEffect(effectiveDraftKey, initialDraft) {
        if (input.isEmpty() && initialDraft.isNotEmpty()) {
            spokenTail = null
            input = initialDraft
        }
    }
    // Stored drafts arrive after the first composition. Only user edits may write them
    // back. Publishing an initial empty field here can erase a restored or failed send.
    fun editDraft(text: String) {
        spokenTail = null
        input = text
        onDraftChange?.invoke(text)
    }
    var agentMenuOpen by remember { mutableStateOf(false) }
    var modelMenuOpen by remember(chat.conversationId, chat.agentId, pendingAgentId) { mutableStateOf(false) }
    var builtinModeConfirm by remember(effectiveDraftKey, chat.agentId, pendingAgentId, modelOptions) {
        mutableStateOf<V2ModelOption?>(null)
    }
    val selectableModels = remember(modelOptions) { availableModelChoices(modelOptions) }
    val modelSelectionEnabled = !chat.isAssistant && canSwitchModel && selectableModels.isNotEmpty() && !locked
    val showModelMenu = modelMenuOpen && modelSelectionEnabled
    LaunchedEffect(effectiveDraftKey, chat.agentId, modelSelectionEnabled, chat.model.isBlank()) {
        if (!modelSelectionEnabled) modelMenuOpen = false
        else if (chat.model.isBlank() && pendingAgentId == null) modelMenuOpen = true
    }
    LaunchedEffect(showModelMenu, chat.agentId) { if (showModelMenu) onOpenModels() }
    var contextInfoOpen by remember { mutableStateOf(false) }
    val swarmId = chat.conversationId?.takeUnless { chat.isAssistant }
    var swarm by remember(swarmId) { mutableStateOf(false) }
    LaunchedEffect(swarmId) {
        if (swarmId != null) swarm = runCatching { teamApi().getTask(swarmId).teamMode }.getOrDefault(false)
    }
    var headerMenuOpen by remember { mutableStateOf(false) }
    var showWake by remember(chat.conversationId) { mutableStateOf(false) }
    if (showWake) chat.conversationId?.let { id ->
        ConversationWakeDialog(id, chat.isAssistant) { showWake = false }
    }
    var modeSheetOpen by remember { mutableStateOf(false) }
    var designSheetOpen by remember { mutableStateOf(false) }
    var creationSheetOpen by remember { mutableStateOf(false) }
    var forwardSheetOpen by remember { mutableStateOf(false) }
    var delegateSheet by remember(chat.conversationId) { mutableStateOf(false) }
    var delegateTarget by remember(chat.conversationId) { mutableStateOf<Task?>(null) }
    var canDelegate by remember(chat.conversationId) { mutableStateOf(false) }
    LaunchedEffect(chat.isAssistant, chat.conversationId) {
        val id = chat.conversationId
        if (chat.isAssistant && id != null) {
            canDelegate = runCatching { teamApi().wakeStatus(id).delegation }.getOrDefault(false)
        }
    }
    // 流式跟随：默认贴底；用户一旦拖动消息列表就暂停，直到自己回到底部或点「回到最新」。
    var followingStream by remember(chat.conversationId) { mutableStateOf(true) }
    var unseenWhileAway by remember(chat.conversationId) { mutableStateOf(false) }
    var lastSeenRevision by remember(chat.conversationId) { mutableStateOf(stream.revision) }
    val scope = rememberCoroutineScope()
    // 命令与权限审批只走原消息里的专用卡片。
    val pendingApproval = messages.lastOrNull {
        it.kind == "decision" && it.approvalCard?.status == "pending" && it.approvalCard.expired != true
    }?.approvalCard
    val choice = pendingChoice?.takeIf {
        onChoose != null && pendingApproval == null && !chat.conversationId.isNullOrBlank()
    }
    var choiceOpen by remember(effectiveDraftKey, chat.conversationId, choice) { mutableStateOf(false) }
    val effectiveRunning = sending || taskRunning
    val canQueue = queue.supported && effectiveRunning && !chat.isAssistant && pendingApproval == null
    val inputEnabled = !locked
    // Use only the visible editor. An empty field can be intentional after clearing or sending.
    val dictate = rememberDictate(effectiveDraftKey, input, inputEnabled) { before, after ->
        if (input == before) {
            editDraft(after)
            spokenTail = DictatedTail(before.length, after.length)
        }
    }
    val undoSpeech: (() -> Unit)? = spokenTail?.takeIf { dictate != null && it.resultingLength == input.length }
        ?.let { tail ->
            {
                if (spokenTail === tail && input.length == tail.resultingLength) {
                    editDraft(input.take(tail.originalLength))
                }
            }
        }
    SharedTextPreview(effectiveDraftKey, chat, input, inputEnabled, ::editDraft)
    // Plan 模式只读：不允许挂附件（附件通常会触发写盘与执行）
    val canPickFiles = inputEnabled && !uploading && chat.permissionMode != "plan" &&
        agent.runtime != CREW_RUNTIME && chat.builtin == null && chat.modelKeyId != "flux:newapi"

    val context = LocalContext.current
    val haptics = LocalV2Haptics.current
    val density = LocalDensity.current
    val focusManager = LocalFocusManager.current
    val inputFocus = remember { FocusRequester() }
    var inputFocused by remember { mutableStateOf(false) }
    var bubbleMenu by remember(effectiveDraftKey, chat.conversationId) { mutableStateOf<BubbleMenuTarget?>(null) }
    var excerpt by remember(effectiveDraftKey, chat.conversationId) { mutableStateOf<V2Message?>(null) }
    val voiceScope = remember(effectiveDraftKey, chat.conversationId, locked, inbox?.routeToken) { Any() }
    val voice = rememberReplyReading(voiceScope)
    var spoken by remember(voice) { mutableStateOf<V2Message?>(null) }
    // A generated prompt is a suggestion. Only the composer can send or enqueue it.
    val previewSuggestion: (String) -> Unit = { prompt ->
        if (!inputEnabled || inbox?.suggest(effectiveDraftKey, prompt) != true) {
            Toast.makeText(context, "暂时无法加入这条建议，原草稿已保留", Toast.LENGTH_SHORT).show()
        }
    }
    // 返回时草稿未发送 / 运行中点停止：都先确认，避免一次误触丢掉内容或中断长任务。
    var discardConfirmOpen by rememberSaveable { mutableStateOf(false) }
    // A destructive confirmation is tied to this exact workspace and run. Never restore it
    // across process death or reinterpret it against the next run.
    var stopConfirmOpen by remember(effectiveDraftKey, currentRunId, taskRunning) { mutableStateOf(false) }
    val liveWork = work?.takeIf { !locked && it.task.id == chat.conversationId }
    var workOpen by remember(effectiveDraftKey, chat.conversationId, locked) { mutableStateOf(false) }
    var reviewedWork by remember(effectiveDraftKey, chat.conversationId, locked) { mutableStateOf<ReviewedWork?>(null) }
    // 所有发送入口共用：连点两次只认第一次（建议 chip、气泡「重发」也走这里）。
    val sendGuard = remember { StopTapGuard(windowMs = 800L) }
    val hasDraft = input.isNotBlank() || attachments.isNotEmpty()
    val softQueueInterrupt = LocalSoftQueueInterrupt.current
    val requestSend: (String, Boolean) -> Unit = { text, clearDraft ->
        val hasContent = text.isNotBlank() || attachments.isNotEmpty()
        val canSubmit = !effectiveRunning || canQueue || chat.isAssistant
        val accepted = hasContent && canSubmit && inputEnabled && !uploading && !sendBlocked &&
            sendGuard.tryAccept(SystemClock.elapsedRealtime())
        if (accepted) {
            Log.i(
                FLUX_UX_LOG_TAG,
                "send accepted len=${text.length} attachments=${attachments.size} " +
                    "conversationId=${chat.conversationId}",
            )
            if (canQueue) onEnqueue(text, softQueueInterrupt) else onSend(text)
            if (clearDraft) {
                spokenTail = null
                input = ""
            }
        } else {
            Log.i(
                FLUX_UX_LOG_TAG,
                "send tap ignored enabled=$inputEnabled (debounce or busy)",
            )
        }
    }
    LaunchedEffect(initialMessage, inputEnabled, sendBlocked) {
        if (initialMessage != null && inputEnabled && !sendBlocked) {
            spokenTail = null
            input = initialMessage
            onInitialMessageSent()
            requestSend(initialMessage, true)
        }
    }
    val requestBack: () -> Unit = {
        if (hasDraft) {
            Log.i(
                FLUX_UX_LOG_TAG,
                "back with draft: ask before discarding len=${input.length} " +
                    "attachments=${attachments.size}",
            )
            discardConfirmOpen = true
        } else {
            onBack()
        }
    }
    // 本地 Sheet / 菜单打开时，返回先交给它们；只有“裸”对话页才弹丢弃确认。
    val localOverlayOpen = workOpen || reviewedWork != null || choiceOpen || excerpt != null || modeSheetOpen || designSheetOpen || creationSheetOpen || forwardSheetOpen || bubbleMenu != null ||
        headerMenuOpen || agentMenuOpen || showModelMenu || contextInfoOpen
    // 预览/测试环境可能没有 Activity 的 dispatcher：有才注册，避免组合期崩溃。
    if (LocalOnBackPressedDispatcherOwner.current != null) {
        BackHandler(enabled = hasDraft && !localOverlayOpen) {
            Log.i(FLUX_UX_LOG_TAG, "system back with draft: confirm discard")
            discardConfirmOpen = true
        }
        BackHandler(enabled = bubbleMenu != null) { bubbleMenu = null }
        BackHandler(enabled = choiceOpen) { choiceOpen = false }
        BackHandler(enabled = showModelMenu) {
            focusManager.clearFocus()
            modelMenuOpen = false
        }
    }
    val composerBorder by animateColorAsState(
        targetValue = if (inputFocused) V2Colors.accent.copy(alpha = .45f) else V2Colors.line,
        animationSpec = tween(160),
        label = "chat-composer-border",
    )

    // 服务端可能补发同一条落库消息。保留稳定的列表 key 和唯一的回复。
    val history = remember(messages) {
        val seenIds = HashSet<String>()
        val seenKeys = HashSet<String>()
        messages.filter { message ->
            message.id.isBlank() || seenIds.add(message.id)
        }.mapIndexed { index, message ->
            val base = message.id.ifBlank { "chat-message-$index" }
            val unique = if (seenKeys.add(base)) base else "$base#$index"
            message to unique
        }
    }
    val turn = stream.turnOutput()
    val persistedReply = turn.persistedReply(history.map { it.first })
    val savedReply = persistedReply?.let { it.copy(text = turn.legacyAnswer(it.text)) }
    val displayedMessages = history.filterNot { it.first === persistedReply }
    fun stillVisible(message: V2Message): Boolean =
        savedReply == message || displayedMessages.any { it.first == message }
    // Keep listening independent of the composer and of every task action.
    // If a saved reply is replaced or removed, stop using the stale text.
    val audible = spoken?.let(::stillVisible) == true && !locked
    LaunchedEffect(voice, audible, voice.playing, voice.error) {
        voice.error?.let {
            Toast.makeText(context, it, Toast.LENGTH_LONG).show()
            voice.stop()
        }
        if (!audible && voice.playing) voice.stop()
        if (!voice.playing) spoken = null
    }
    val lastDisplayedAgent = displayedMessages.lastOrNull { (message, _) ->
        message.role == V2MessageRole.AGENT
    }?.first
    val streamContinuesAgent = lastDisplayedAgent != null &&
        displayedMessages.last().first.role == V2MessageRole.AGENT &&
        (lastDisplayedAgent.runId.isBlank() || stream.runId.isBlank() ||
            lastDisplayedAgent.runId == stream.runId)
    val firstMessage = history.firstOrNull()?.first
    val traceRun = runSummaries[savedReply?.runId.orEmpty().ifBlank { stream.runId.ifBlank { currentRunId.orEmpty() } }]
    val interruptedRun = traceRun?.takeIf { run ->
        run.wasInterrupted && !stream.liveActive && displayedMessages.none { (message, _) ->
            message.role == V2MessageRole.AGENT && message.runId == run.runId
        }
    }
    val liveAnswer = turn.answer
    val failedOrStopped = stream.cancelled || stream.terminalError != null || traceRun?.wasInterrupted == true
    val process = if (failedOrStopped && savedReply != null && liveAnswer != null &&
        !streamAnswerMatchesPersisted(liveAnswer.text, savedReply.text)
    ) stream else turn.process
    val replyText = savedReply?.text ?: liveAnswer?.text
    val writing = savedReply == null && liveAnswer != null && stream.liveActive &&
        stream.stages.lastOrNull()?.id == liveAnswer.id
    val timeline = process.stages.timelineRows()
    val currentStageId = stream.stages.lastOrNull()?.id?.takeIf { stream.liveActive }
    val showStreamTurn = stream.liveActive || stream.hasActivity || savedReply != null
    // 运行时可在任务栏查看进度，列表底部只在结束后留总用时。
    val showStreamFooter = showStreamTurn && !stream.liveActive && !writing &&
        (stream.runEndedAtMs != null || traceRun != null || !replyText.isNullOrBlank())
    val showStreamStatus = stream.terminalError != null ||
        (stream.cancelled && interruptedRun == null) ||
        stream.connection == StreamConnection.RECONNECTING ||
        stream.connection == StreamConnection.FAILED
    val showNewChatHero = chat.handoff == null && history.isEmpty() && chat.conversationId == null
    val showPendingChanges = pendingChangeCount > 0 && onOpenChanges != null
    val bottomIndex = (if (chat.handoff != null || showNewChatHero) 1 else 0) +
        (if (!firstMessage?.time.isNullOrBlank()) 1 else 0) +
        displayedMessages.size +
        (if (swarm && !chat.isAssistant && chat.conversationId != null) 1 else 0) +
        (if (showStreamTurn || sending) 1 else 0) +
        (if (timeline.isNotEmpty() || process.errorLines.isNotEmpty()) 1 else 0) +
        (if (replyText != null) 1 else 0) +
        (if (showStreamFooter || interruptedRun != null) 1 else 0) +
        (if (showPendingChanges) 1 else 0) +
        proposalCards.size +
        (if (showStreamStatus) 1 else 0) - 1

    // 手指拖动 = 用户想自己看：立即停止跟随。程序化 scrollToItem 不会产生 DragInteraction，
    // 所以贴底滚动本身不会把跟随关掉。
    LaunchedEffect(listState) {
        listState.interactionSource.interactions.collect { interaction ->
            if (interaction is DragInteraction.Start && followingStream) {
                followingStream = false
                Log.i(FLUX_UX_LOG_TAG, "stream follow paused by user drag")
            }
        }
    }
    // 用户自己滑回底部（或内容本来就没超出屏幕）：恢复跟随。
    LaunchedEffect(listState) {
        snapshotFlow { !listState.canScrollForward && !listState.isScrollInProgress }
            .distinctUntilChanged()
            .collect { atBottom ->
                if (atBottom && !followingStream) {
                    followingStream = true
                    unseenWhileAway = false
                    Log.i(FLUX_UX_LOG_TAG, "stream follow resumed at bottom")
                }
            }
    }
    // 跟随模式：内容一变化就贴到最后一项的**底部**；非跟随模式只记「有新内容」，绝不再把用户拽下去。
    LaunchedEffect(
        displayedMessages.size,
        stream.revision,
        showStreamTurn,
        sending,
        bottomIndex,
        followingStream,
        chat.conversationId,
    ) {
        if (bottomIndex < 0) return@LaunchedEffect
        if (!followingStream) {
            if (stream.revision != lastSeenRevision) {
                unseenWhileAway = true
                lastSeenRevision = stream.revision
            }
            return@LaunchedEffect
        }
        unseenWhileAway = false
        lastSeenRevision = stream.revision
        // 等首帧布局完成再定位：还没量出高度时滚动会被夹到顶部
        withFrameNanos { }
        // 用户自己滑回底部触发恢复跟随时，列表已经在真正底部：此时再滚会把
        // 最后一项的顶部对齐视口（长消息 = 被拽回开头），所以直接稳住。
        if (listState.canScrollForward) {
            listState.scrollToBottomOfItem(bottomIndex)
        }
    }
    // 最后一项自己变高（流式正文变长 / 步骤条展开等）时继续贴它的末尾。
    // 只看上面的内容 key 不够：高度变化不一定伴随 revision 变化。
    LaunchedEffect(listState, followingStream, bottomIndex) {
        if (!followingStream || bottomIndex < 0) return@LaunchedEffect
        snapshotFlow {
            val info = listState.layoutInfo
            val item = info.visibleItemsInfo.firstOrNull { it.index == bottomIndex }
            item?.let { it.offset + it.size }
        }
            .distinctUntilChanged()
            .collect { end ->
                if (end != null && listState.canScrollForward) {
                    listState.scrollToBottomOfItem(bottomIndex)
                }
            }
    }
    val jumpToBottom: () -> Unit = {
        followingStream = true
        unseenWhileAway = false
        lastSeenRevision = stream.revision
        Log.i(
            FLUX_UX_LOG_TAG,
            "jump to bottom tapped messages=${messages.size} revision=${stream.revision}",
        )
        scope.launch {
            // 「回到最新」同样贴最后一项的末尾，不能滚到长消息开头。
            if (bottomIndex >= 0) listState.scrollToBottomOfItem(bottomIndex)
        }
    }

    BoxWithConstraints(Modifier.fillMaxSize().imePadding()) {
    // 气泡长按菜单：以气泡在根容器里的位置为锚点，越界时翻到上方
    val openBubbleMenu: (V2Message, Rect) -> Unit = { message, rect ->
        haptics?.play(V2HapticLevel.TICK)
        val leftPx = v2ClampMenuLeftPx(
            bubbleLeftPx = rect.left,
            rootWidthPx = with(density) { maxWidth.toPx() },
            menuWidthPx = with(density) { 146.dp.toPx() },
            marginPx = with(density) { 8.dp.toPx() },
        )
        val left = with(density) { leftPx.toDp() }
        val below = with(density) { rect.bottom.toDp() } + 6.dp
        val menuHeight = if (message.canPickText()) 204.dp else 156.dp
        val above = with(density) { rect.top.toDp() } - menuHeight - 6.dp
        val top = if (below + menuHeight > maxHeight - 8.dp) above.coerceAtLeast(8.dp) else below
        bubbleMenu = BubbleMenuTarget(message, left, top)
    }
    Column(Modifier.fillMaxSize()) {
        Row(
            Modifier.fillMaxWidth().padding(start = 12.dp, end = 12.dp, top = 6.dp + extraTop, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            // 新建对话还没聊过：左上角是关闭（×），与设计稿 07 一致
            val isNewChat = chat.conversationId == null && messages.isEmpty()
            if (showBack) {
                RoundIconButton(
                    if (isNewChat) Icons.Outlined.Close else Icons.Outlined.ArrowBack,
                    requestBack,
                    size = 34.dp,
                    iconSize = 18.dp,
                    contentDescription = if (isNewChat) "关闭" else "返回",
                )
            } else {
                Spacer(Modifier.width(34.dp))
            }
            val headerSubtitle = headerStatus ?: if (chat.conversationId == null) null else chat.device
            val listening = voice.playing && audible
            Column(
                Modifier.weight(1f).padding(horizontal = 10.dp).then(
                    if (listening) Modifier.heightIn(min = 48.dp).clip(RoundedCornerShape(12.dp))
                        .clickable(onClickLabel = "停止朗读", onClick = voice::stop)
                    else Modifier,
                ),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Label(
                    chat.title.ifBlank { if (chat.conversationId == null) "新对话" else "对话" },
                    16f,
                    V2Colors.ink(.95f),
                    FontWeight.SemiBold,
                    maxLines = 1,
                    textAlign = TextAlign.Center,
                )
                if (listening) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        if (!headerStatus.isNullOrBlank()) {
                            Label(headerStatus, 11f, V2Colors.ink(.60f), modifier = Modifier.weight(1f, fill = false), maxLines = 1)
                        }
                        Icon(Icons.AutoMirrored.Outlined.VolumeUp, null, Modifier.size(15.dp), tint = V2Colors.accent)
                        Label("停止朗读", 12f, V2Colors.accent, FontWeight.SemiBold)
                    }
                } else if (!headerSubtitle.isNullOrBlank()) {
                    Spacer(Modifier.height(2.dp))
                    Label(
                        headerSubtitle,
                        11f,
                        V2Colors.ink(.40f),
                        maxLines = 1,
                        textAlign = TextAlign.Center,
                    )
                }
            }
            if (liveWork?.showButton == true) {
                ConversationWorkButton(liveWork.liveCount) {
                    focusManager.clearFocus()
                    workOpen = true
                    onRefreshWork()
                }
            }
            Box {
                RoundIconButton(
                    Icons.Outlined.MoreHoriz,
                    onClick = { headerMenuOpen = true },
                    size = 34.dp,
                    iconSize = 18.dp,
                    contentDescription = "更多",
                )
                FluxPickerMenu(
                    expanded = headerMenuOpen,
                    onDismissRequest = { headerMenuOpen = false },
                    width = 224.dp,
                    testTag = "v2_chat_header_menu",
                    alignToAnchorEnd = true,
                ) {
                    if (chat.conversationId != null) {
                        FluxMenuRow(
                            icon = Icons.Outlined.History,
                            label = if (chat.isAssistant) "主动跟进" else "后台唤醒",
                            onClick = { headerMenuOpen = false; showWake = true },
                        )
                    }
                    val board = onOpenAssistantBoard
                    if (board != null) {
                        FluxMenuRow(
                            icon = Icons.Outlined.Dashboard,
                            label = "助理进度",
                            onClick = {
                                headerMenuOpen = false
                                board()
                            },
                        )
                    }
                    val assistantSettings = onOpenAssistantSettings
                    if (assistantSettings != null) {
                        FluxMenuRow(
                            icon = Icons.Outlined.Tune,
                            label = "助理设置",
                            onClick = {
                                headerMenuOpen = false
                                assistantSettings()
                            },
                        )
                    }
                    if (!chat.isAssistant && canSwitchAgent) {
                        FluxMenuRow(
                            icon = Icons.Outlined.SwapHoriz,
                            label = "切换 Agent 与模型",
                            onClick = {
                                headerMenuOpen = false
                                if (agentOptions.isNotEmpty()) agentMenuOpen = true else onOpenAgentPicker()
                            },
                        )
                    }
                    if (showDelete) {
                        FluxMenuRow(
                            icon = Icons.Outlined.Delete,
                            label = "删除对话",
                            danger = true,
                            onClick = {
                                headerMenuOpen = false
                                onDelete()
                            },
                        )
                    }
                }
            }
        }

        if (showHandoff) {
            HandoffBanner(device = chat.device)
        }

        // 上下文占用不再占顶部整行：移到输入行右侧的环形指示。
        if (notice != null) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 4.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(V2Colors.amber500.copy(alpha = .08f))
                    .border(1.dp, V2Colors.amber500.copy(alpha = .22f), RoundedCornerShape(12.dp))
                    .padding(horizontal = 12.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Label(notice, 10f, V2Colors.amber700, modifier = Modifier.weight(1f))
                Spacer(Modifier.width(8.dp))
                if (locked && onRetryLoad != null) {
                    Box(
                        Modifier.heightIn(min = 48.dp).clickable(onClick = onRetryLoad)
                            .padding(horizontal = 8.dp),
                        contentAlignment = Alignment.Center,
                    ) { Label("重新加载", 12f, V2Colors.amber700, FontWeight.SemiBold) }
                } else {
                    Box(
                        Modifier.size(48.dp).clickable(onClick = onDismissNotice),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            Icons.Outlined.Close,
                            contentDescription = "关闭提示",
                            tint = V2Colors.amber700.copy(alpha = .7f),
                            modifier = Modifier.size(14.dp),
                        )
                    }
                }
            }
        }

        val messageList: @Composable () -> Unit = {
            LazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .testTag(V2ChatTags.MESSAGE_LIST)
                    .clickable(
                        interactionSource = remember { MutableInteractionSource() },
                        indication = null,
                    ) { focusManager.clearFocus() },
                state = listState,
                contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                if (chat.handoff != null) {
                    item(key = "context-handoff-preview") { HandoffPreviewCard(chat.handoff.preview) }
                } else if (showNewChatHero) {
                    // 新对话空态：居中提示可以做什么（设计稿 07）
                    item(key = "new-chat-hero") {
                        Box(
                            Modifier.fillMaxWidth().fillParentMaxHeight(.68f),
                            contentAlignment = Alignment.Center,
                        ) { NewChatHero() }
                    }
                }
                val firstTime = firstMessage?.time
                if (!firstTime.isNullOrBlank()) {
                    // 日期分隔：与设计稿一致，只在首条消息上方标一次时间
                    item(key = "date-separator") {
                        ChatDateSeparator(firstTime, firstMessage?.createdAtEpoch)
                    }
                }
                itemsIndexed(
                    displayedMessages,
                    // 稳定且唯一 key：流式增量刷新时历史气泡不会被当成新 item 重建（滚动位置也不跳），
                    // 收尾时的重复 id 也不会撞 key 崩溃。
                    key = { _, entry -> entry.second },
                ) { index, entry ->
                    val message = entry.first
                    val previousMessage = displayedMessages.getOrNull(index - 1)?.first
                    val showAgentHeader = message.role != V2MessageRole.AGENT ||
                        previousMessage?.role != V2MessageRole.AGENT ||
                        (message.runId.isNotBlank() && previousMessage.runId.isNotBlank() &&
                            message.runId != previousMessage.runId)
                    // 不做入场动画：像微信一样，消息直接出现。
                    if (message.kind == "decision" && pendingApproval != null && message.approvalCard?.id == pendingApproval.id) {
                        ApprovalCardMessage(pendingApproval, message.time,
                            { if (!approvalBusy) onAllowApproval(it) },
                            { if (!approvalBusy) onDenyApproval(it) }, busy = approvalBusy)
                        return@itemsIndexed
                    }
                    MessageRow(
                        message = message,
                        run = runSummaries[message.runId],
                        agentName = authorName,
                        showAgentHeader = showAgentHeader,
                        onOpenRunTrace = onOpenRunTrace,
                        onOpenUrl = onOpenUrl,
                        onOpenDesign = onOpenDesign,
                        onOpenArtifact = onOpenArtifact,
                        onSend = previewSuggestion,
                        onLongPress = openBubbleMenu,
                        onSubmitSecureInput = onSubmitSecureInput,
                        secureInputBusy = secureInputBusy,
                    )
                    AssistantReferences(message, onOpenDelegatedTask, onOpenConversationSource, Modifier.padding(start = 30.dp))
                }
                if (swarm && !chat.isAssistant && chat.conversationId != null) {
                    item(key = "team-jobs") {
                        TeamJobsCard(chat.conversationId, Modifier.padding(start = 30.dp)) {
                            stopConfirmOpen = true
                        }
                    }
                }
                if (showStreamTurn) {
                    if (!streamContinuesAgent) {
                        item(key = "stream-author") {
                            ChatAgentHeader(authorName, savedReply?.let { message ->
                                { bounds -> openBubbleMenu(message, bounds) }
                            })
                        }
                    }
                    val contentInset = Modifier.padding(start = 30.dp)
                    if (timeline.isNotEmpty() || process.errorLines.isNotEmpty()) {
                        // 思考 / 正文 / 命令全部在同一条连续工作流里：一个 item 包住整条时间线，
                        // 视觉上是过程记录而不是「执行过程」消息块。
                        item(key = "stream-timeline") {
                            ConversationFlow(
                                runId = stream.runId,
                                rows = timeline,
                                errorLines = process.errorLines,
                                currentStageId = currentStageId,
                                live = process.liveActive,
                                modifier = contentInset,
                                onOpenUrl = onOpenUrl,
                                onSend = previewSuggestion,
                                onInspect = {
                                    // 手动查看中间步骤时，后续输出留在下方。
                                    if (listState.canScrollBackward) followingStream = false
                                },
                            )
                        }
                    }
                    if (replyText != null) {
                        // 未分相的旧流转为正文时沿用那段文字的 key，阅读位置不会跳动。
                        val replyKey = if (liveAnswer != null && process !== stream) {
                            "stream-stage-${liveAnswer.id}"
                        } else {
                            "stream-answer"
                        }
                        item(key = replyKey) {
                            Box(Modifier.fillMaxWidth().then(contentInset)) {
                                if (savedReply != null) {
                                    Column {
                                        RichMessageBody(savedReply.text, onOpenUrl = onOpenUrl, onAction = previewSuggestion)
                                        AssistantReferences(savedReply, onOpenDelegatedTask, onOpenConversationSource)
                                    }
                                } else {
                                    RichMessageBody(replyText, streaming = writing, onOpenUrl = onOpenUrl, onAction = previewSuggestion)
                                }
                            }
                        }
                    }
                    if (showStreamFooter && interruptedRun == null) {
                        item(key = "stream-footer") {
                            StreamRunFooter(
                                stream = stream,
                                modifier = contentInset,
                                durationMs = traceRun?.durationMs,
                                onOpenTrace = traceRun?.let { run -> { onOpenRunTrace(run.runId) } },
                                onCopy = replyText?.takeIf { it.isNotBlank() }?.let { text ->
                                    { copyChatText(context, text) }
                                },
                            )
                        }
                    }
                } else if (sending) {
                    item(key = "waiting-agent") {
                        Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                            AuiThinkingLoader(
                                phases = listOf(if (chat.isAssistant) "助理正在回复" else "等待 Agent 响应"),
                                phaseIndex = 0,
                                size = AuiThinkingSize.SM,
                                variant = AuiThinkingVariant.PLAIN,
                            )
                        }
                    }
                }
                if (interruptedRun != null) {
                    item(key = "interrupted-run-${interruptedRun.runId}") {
                        InterruptedRunCard(
                            run = interruptedRun,
                            onOpenTrace = { onOpenRunTrace(interruptedRun.runId) },
                            onCopy = replyText?.takeIf { it.isNotBlank() }?.let { text ->
                                { copyChatText(context, text) }
                            },
                        )
                    }
                }
                val openChanges = onOpenChanges
                if (pendingChangeCount > 0 && openChanges != null) {
                    item(key = "pending-changes") {
                        PendingChangesCard(
                            count = pendingChangeCount,
                            added = pendingChangeAdded,
                            removed = pendingChangeRemoved,
                            onClick = openChanges,
                        )
                    }
                }
                items(proposalCards, key = { card -> "proposal-result-${card.id}" }) { card ->
                    val repairId = card.repairId
                    ProposalResultCard(
                        card = card,
                        onOpenChanges = openChanges,
                        onRepair = if (repairId != null && onRepairProposal != null) {
                            { onRepairProposal(repairId) }
                        } else {
                            null
                        },
                        repairEnabled = !taskRunning && !sendBlocked && !sending,
                        repairing = repairingProposal && repairId != null,
                    )
                }
                if (showStreamStatus) {
                    // 行内状态：重连中 / 终态错误 + 重试 / 已停止。不遮挡内容、不弹窗。
                    item(key = "stream-status") {
                        StreamStatusRow(stream = stream, onRetry = onRetryStream)
                    }
                }
            }
        }
        Box(Modifier.weight(1f).fillMaxWidth()) {
            val refresh = onRefresh
            if (refresh != null) {
                V2PullRefresh(
                    modifier = Modifier.fillMaxSize(),
                    onRefresh = refresh,
                ) { messageList() }
            } else {
                messageList()
            }
            // 离开底部后浮出「回到最新」；有新内容时换文案，点一下恢复跟随。
            if (!followingStream && (messages.isNotEmpty() || showStreamTurn)) {
                JumpToBottomButton(
                    hasNewContent = unseenWhileAway,
                    onClick = jumpToBottom,
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .padding(end = 16.dp, bottom = 10.dp),
                )
            }
        }

        if (choice != null) {
            ChoicePrompt(choice, approvalBusy) {
                focusManager.clearFocus()
                choiceOpen = true
            }
        }
        // 建议只在新对话里出现；老对话直接继续聊，不再占一行
        if (suggestions.isNotEmpty() && !locked && chat.conversationId == null) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                suggestions.forEach { suggestion ->
                    // 外层 48dp 负责触摸目标，内层保持原来的胶囊视觉尺寸。
                    Box(
                        Modifier
                            .defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                            .v2Pressable(pressScale = .96f, enabled = inputEnabled) {
                                requestSend(suggestion, false)
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        Box(
                            Modifier
                                .clip(RoundedCornerShape(999.dp))
                                .background(V2Colors.surface(.45f))
                                .border(1.dp, V2Colors.ink(.07f), RoundedCornerShape(999.dp))
                                .padding(horizontal = 12.dp, vertical = 7.dp),
                        ) {
                            Label(suggestion, 11.5f, V2Colors.ink(.46f))
                        }
                    }
                }
            }
            Spacer(Modifier.height(6.dp))
        }

        // 权限模式收进输入卡里的盾牌按钮，不再单独占一行
        if (chat.conversationId == null) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Label("决策方式", 9.5f, V2Colors.ink(.32f), mono = true)
                DecisionModeChip("AI 自己定", chat.decisionMode != "manual") {
                    onDecisionModeChange("auto")
                }
                DecisionModeChip("停下来问我", chat.decisionMode == "manual") {
                    onDecisionModeChange("manual")
                }
            }
            Spacer(Modifier.height(4.dp))
        }

        // 上下文将满：就在输入框上方问一句，不打断正在进行的对话
        if (contextPromptVisible && contextUsage != null) {
            ContextPromptCard(
                usage = contextUsage,
                busy = handoffBusy,
                onContinue = onContinueContext,
                onNewChat = onStartNewWithSummary,
            )
            Spacer(Modifier.height(6.dp))
        }

        // 完全访问 / 免审核不再在输入框上方常驻提示条：盾牌图标仍随当前模式变化。

        // 输入框上方：待发送附件 / 上传中状态；发送成功后由状态层清空
        if (attachments.isNotEmpty() || uploading) {
            Row(
                Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (uploading) UploadingAttachmentChip()
                attachments.forEach { file ->
                    AttachmentChip(
                        name = file.name,
                        size = file.size,
                        onRemove = { onRemoveAttachment(file.id) },
                    )
                }
            }
            Spacer(Modifier.height(6.dp))
        }

        // 输入卡：第一行正文，第二行工具条（附件 / 权限 / Agent·模型·上下文 / 发送）
        val composerShape = RoundedCornerShape(26.dp)
        Column(
            Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp)
                .testTag(V2ComposerTags.ROOT)
                .clip(composerShape)
                .background(V2Colors.surface)
                .border(1.dp, composerBorder, composerShape)
                .padding(start = 12.dp, end = 6.dp, top = 12.dp, bottom = 10.dp),
        ) {
            // 第一行只放正文输入：模型立方体与上下文环移到下方工具条，
            // 和 Agent / 权限 / 发送排成一行，输入区不再被右侧图标压缩。
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
                Box(Modifier.weight(1f).heightIn(min = 22.dp)) {
                    if (input.isEmpty()) {
                        Label(
                            when {
                                locked && onRetryLoad != null -> "加载失败，重试后可继续"
                                locked -> "正在加载对话…"
                                uploading -> "附件上传中…"
                                sending -> "等待 ${agent.name} 回复…"
                                chat.permissionMode == "plan" -> "让 Agent 先出计划，不动手…"
                                else -> "继续说…"
                            },
                            14.5f,
                            V2Colors.ink(.30f),
                        )
                    }
                    BasicTextField(
                        value = input,
                        onValueChange = { editDraft(it) },
                        modifier = Modifier
                            .fillMaxWidth()
                            .testTag(V2ComposerTags.INPUT)
                            .focusRequester(inputFocus)
                            .onFocusChanged { inputFocused = it.isFocused },
                        enabled = inputEnabled,
                        textStyle = TextStyle(fontSize = 14.5.sp, lineHeight = 21.sp, color = V2Colors.ink(.90f)),
                        cursorBrush = SolidColor(V2Colors.accent),
                        maxLines = 5,
                    )
                }
            }
            Spacer(Modifier.height(10.dp))
            // 底部工具条，从左到右：+、权限盾牌、（空档）、Agent 官方图标、
            // 模型线框立方体、上下文环、发送。
            // 固定尺寸图标不用文字撑宽，窄屏 + 大字号下盾牌与发送仍然完整可见。
            Row(
                Modifier.fillMaxWidth().testTag(V2ComposerTags.TOOLBAR),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                AttachmentPickerButton(
                    onDelegate = if (canDelegate && forwardTaskOptions != null) {
                        { delegateSheet = true }
                    } else null,
                    swarmId = swarmId,
                    onSwarm = { swarm = it },
                    enabled = canPickFiles,
                    draftKey = effectiveDraftKey,
                    onDictate = dictate?.let { launch -> { voice.stop(); launch() } },
                    onUndoDictation = undoSpeech,
                    onPicked = onAddAttachments,
                    onPickCreation = when {
                        creationOptions != null -> {
                            {
                                onRequestCreations()
                                creationSheetOpen = true
                            }
                        }
                        designOptions != null -> {
                            {
                                onRequestDesigns()
                                designSheetOpen = true
                            }
                        }
                        else -> null
                    },
                    onPickForwardTask = if (forwardTaskOptions != null) {
                        { forwardSheetOpen = true }
                    } else {
                        null
                    },
                )
                if (swarm) {
                    Icon(
                        Icons.Outlined.Groups,
                        contentDescription = "Swarm 团队模式已开启",
                        tint = V2Colors.accent,
                        modifier = Modifier.size(18.dp).testTag(V2ComposerTags.SWARM_ICON),
                    )
                }
                if (!chat.isAssistant) {
                    // 权限模式：盾牌圆钮打开四选一面板，只影响后续消息。
                    // 外层 48dp 只负责触摸目标，内层 32dp 保持原有视觉尺寸。
                    Box(
                        Modifier
                            .size(48.dp)
                            .testTag(V2ComposerTags.PERMISSION)
                            .clip(CircleShape)
                            .clickable(enabled = !locked) {
                                Log.i(FLUX_UX_LOG_TAG, "permission sheet opened locked=$locked")
                                modeSheetOpen = true
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        val permissionMeta = permissionModeMeta(chat.permissionMode)
                        Box(
                            Modifier
                                .size(32.dp)
                                .clip(CircleShape)
                                .background(permissionMeta.color.copy(alpha = .08f))
                                .border(1.dp, permissionMeta.color.copy(alpha = .26f), CircleShape),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                permissionMeta.icon,
                                contentDescription = "对话权限模式：${permissionMeta.name}",
                                tint = if (locked) V2Colors.ink(.22f) else permissionMeta.color,
                                modifier = Modifier.size(16.dp),
                            )
                        }
                    }
                    // 中间空档把右侧图标组顶到工具条末端；宽度不足时只压缩空档，
                    // 加号 / 盾牌 / 发送仍按固定尺寸量出来，不会消失。
                }
                Spacer(Modifier.weight(1f))
                if (!chat.isAssistant) {
                    // Agent 触发器只画官方运行时图标：当前 Agent 名称放进 contentDescription
                    // 与下拉菜单，不再用 weight / fillMaxWidth 拉满，避免名字后拖出一长截空尾。
                    Box(Modifier.testTag(V2ComposerTags.MODEL_CHIP)) {
                        AgentPill(
                            agent = agent,
                            pendingAgentLabel = pendingAgentLabel,
                            enabled = !locked,
                            size = 44.dp,
                            onClick = {
                                if (agentOptions.isNotEmpty()) {
                                    agentMenuOpen = true
                                } else {
                                    onOpenAgentPicker()
                                }
                            },
                        )
                        // 菜单仍保留图标 + Agent 名称（以及排队/选中信息），方便同 runtime 的多个 Agent 区分。
                        FluxAgentMenu(
                            expanded = agentMenuOpen && agentOptions.isNotEmpty(),
                            onDismissRequest = { agentMenuOpen = false },
                            options = agentOptions,
                            currentAgentId = chat.agentId,
                            currentModel = chat.model,
                            currentModelKeyId = chat.modelKeyId,
                            pendingAgentId = pendingAgentId,
                            onPick = { agentId ->
                                // 已排队时再点当前 Agent = 撤销排队，后端会把 pending 清掉
                                if (agentId != chat.agentId || pendingAgentId != null) onSwitchAgent(agentId)
                            },
                        )
                    }
                    ModelCubeButton(
                        enabled = modelSelectionEnabled,
                        onClick = {
                            focusManager.clearFocus()
                            modelMenuOpen = true
                        },
                        diameter = 40.dp,
                    )
                }
                // 上下文占用环：真实对话才有数据；新建对话不显示空仪表。
                if (chat.conversationId != null && contextUsage != null) {
                    Box {
                        ContextRingButton(
                            usage = contextUsage,
                            onClick = { contextInfoOpen = true },
                            diameter = 40.dp,
                        )
                        FluxPickerMenu(
                            expanded = contextInfoOpen,
                            onDismissRequest = { contextInfoOpen = false },
                            width = 276.dp,
                            testTag = "v2_context_info_menu",
                            alignToAnchorEnd = true,
                        ) {
                            Box(Modifier.padding(horizontal = 2.dp, vertical = 2.dp)) {
                                ContextInfoContent(contextUsage)
                            }
                        }
                    }
                }
                val enabled = hasDraft && inputEnabled && !uploading && !sendBlocked &&
                    (!effectiveRunning || canQueue || chat.isAssistant)
                val awaitingFirstTask = sending && chat.conversationId == null
                // 停止中 > 有草稿时发送 > 执行中停止 > 空闲禁用。
                ChatSendButton(
                    // 首个建任务请求尚未返回 ID 时始终可取消，输入补充内容也不遮住停止入口。
                    running = effectiveRunning && (!hasDraft || awaitingFirstTask) && !chat.isAssistant,
                    sendEnabled = enabled,
                    stopping = stopping,
                    onSend = {
                        requestSend(input.trim(), true)
                    },
                    onStop = {
                        when {
                            liveWork == null && !locked && work == null -> stopConfirmOpen = true
                            liveWork?.target != null && !workBusy -> {
                                reviewedWork = ReviewedWork.Stop(liveWork.target, chat.title)
                            }
                            else -> {
                                onRefreshWork()
                                Toast.makeText(context, "正在核对本轮状态，请稍后再试", Toast.LENGTH_SHORT).show()
                            }
                        }
                    },
                )
            }
        }
        Spacer(Modifier.height(16.dp))
    }
    // SheetFrame 需要整页约束，与输入栏一起布局会挤压消息列表。
    if (choiceOpen && choice != null && onChoose != null) {
        ChoiceSheet(choice, approvalBusy, onDismiss = { choiceOpen = false }) { reviewed, label ->
            choiceOpen = false
            onChoose(reviewed, label)
        }
    }
    if (showModelMenu) {
        FluxModelMenu(
            options = selectableModels,
            currentModel = if (chat.builtin != null && (chat.permissionMode != "normal" ||
                selectableModels.none { it.builtin == chat.builtin })) "" else chat.model,
            currentModelKeyId = chat.modelKeyId,
            onRefresh = onRefreshModels.takeIf { selectableModels.any { it.builtin != null } },
            onPick = { option ->
                if (option.builtin == null && option.keyId == "flux:builtin") {
                    onRefreshModels()
                } else if (option.builtin != null && chat.permissionMode != "normal") {
                    builtinModeConfirm = option
                } else {
                    onSwitchModel(option)
                }
            },
            onDismissRequest = {
                focusManager.clearFocus()
                modelMenuOpen = false
            },
        )
    }
    builtinModeConfirm?.takeIf { modelSelectionEnabled && it in selectableModels }?.let { option ->
        FluxConfirmDialog(
            title = "切换到正常模式？",
            message = "内置网关模型 ${option.label} 仅支持正常模式。确认后会切换权限模式并选择该模型，后续执行使用新设置。",
            confirmLabel = "切换并选择",
            dismissLabel = "取消",
            destructive = false,
            onConfirm = {
                builtinModeConfirm = null
                onSwitchBuiltinModel(option)
            },
            onDismiss = { builtinModeConfirm = null },
        )
    }
    // 模式面板与内容平级叠放，避免嵌在 Column 里拿不到高度（设计工作室踩过的坑）
    if (modeSheetOpen) {
        PermissionModeSheet(
            mode = chat.permissionMode,
            modes = chat.permissionModes,
            onSelect = { mode ->
                modeSheetOpen = false
                onPermissionModeChange(mode)
            },
            onDismiss = { modeSheetOpen = false },
        )
    }
    val pendingDesigns = designOptions
    if (designSheetOpen && pendingDesigns != null) {
        DesignPickSheet(
            designs = pendingDesigns,
            loading = designsLoading,
            onPick = { design ->
                designSheetOpen = false
                onPickDesign(design)
            },
            onDismiss = { designSheetOpen = false },
        )
    }
    val pendingCreations = creationOptions
    if (creationSheetOpen && pendingCreations != null) {
        CreationPickSheet(
            items = pendingCreations,
            loading = creationsLoading,
            onPick = { item ->
                creationSheetOpen = false
                onPickCreation(item)
            },
            onDismiss = { creationSheetOpen = false },
        )
    }
    if (delegateSheet) {
        ForwardTaskPickSheet(
            tasks = forwardTaskOptions.orEmpty().filter {
                it.origin == "chat" && it.modelSource != "flux" && it.offerId.isNullOrBlank() &&
                    it.status in setOf("completed", "running", "waiting_for_user_decision")
            },
            delegate = true,
            onPick = { delegateSheet = false; delegateTarget = it },
            onDismiss = { delegateSheet = false },
        )
    }
    delegateTarget?.let { target ->
        var instruction by remember(target.id) { mutableStateOf(input.trim()) }
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { delegateTarget = null },
            title = { androidx.compose.material3.Text("派给 " + target.description.take(45)) },
            text = {
                Column {
                    androidx.compose.material3.Text("沿用目标对话的模型和权限，可能产生费用。完成后只回到这里汇报。")
                    if (attachments.isNotEmpty()) androidx.compose.material3.Text("请先移除附件，派单仅支持文字。")
                    androidx.compose.material3.OutlinedTextField(value = instruction, onValueChange = { instruction = it })
                }
            },
            confirmButton = {
                androidx.compose.material3.TextButton(
                    enabled = inputEnabled && !sendBlocked && !uploading && attachments.isEmpty() && instruction.isNotBlank() && instruction.length <= 7960,
                    onClick = {
                        requestSend("派给 ${target.id} ${instruction.trim()}", false)
                        delegateTarget = null
                    },
                ) { androidx.compose.material3.Text("确认派发") }
            },
            dismissButton = { androidx.compose.material3.TextButton(onClick = { delegateTarget = null }) { androidx.compose.material3.Text("取消") } },
        )
    }
    val pendingForwards = forwardTaskOptions
    if (forwardSheetOpen && pendingForwards != null) {
        ForwardTaskPickSheet(
            tasks = pendingForwards.filter {
                it.id != chat.conversationId && it.origin != "assistant"
            },
            onPick = { target ->
                forwardSheetOpen = false
                onPickForwardTask(target)
            },
            onDismiss = { forwardSheetOpen = false },
        )
    }
    // 气泡长按菜单：透明遮罩关闭，菜单按气泡位置浮层显示
    val menu = bubbleMenu?.takeIf { stillVisible(it.message) }
    if (menu == null && bubbleMenu != null) LaunchedEffect(bubbleMenu) { bubbleMenu = null }
    val request = excerpt
    if (request != null) {
        val picked = request
        // The reviewed reply can disappear or change after a sync, including during the preview.
        val current = stillVisible(picked)
        val body = remember(picked) { picked.excerptBody() }
        if (current && !locked && body != null) {
            ReplyExcerptSheet(
                body = body,
                onDismiss = { excerpt = null },
                onCopy = { copyChatText(context, it) },
                onShare = { launchReplyShare(context, it) },
            )
        } else {
            LaunchedEffect(picked) {
                excerpt = null
                Toast.makeText(context, "暂无可选正文，或回复已更新", Toast.LENGTH_SHORT).show()
            }
        }
    }
    if (menu != null) {
        Box(
            Modifier
                .fillMaxSize()
                .pointerInput(Unit) {
                    detectTapGestures { bubbleMenu = null }
                },
        ) {
            AnimatedVisibility(
                visible = true,
                enter = fadeIn(tween(120)) + scaleIn(initialScale = .94f, animationSpec = tween(160)),
                exit = fadeOut(tween(100)) + scaleOut(targetScale = .96f, animationSpec = tween(120)),
                modifier = Modifier.offset(x = menu.left, y = menu.top),
            ) {
                BubbleMenuCard(
                    canResend = inputEnabled && menu.message.role == V2MessageRole.USER && menu.message.kind == "text",
                    onSelectText = if (menu.message.canPickText() && !locked) ({ readAloud ->
                        bubbleMenu = null
                        voice.stop()
                        if (readAloud) {
                            val body = menu.message.excerptBody()
                            if (body == null || !stillVisible(menu.message)) {
                                Toast.makeText(context, "暂无可朗读的正文", Toast.LENGTH_SHORT).show()
                            } else {
                                spoken = menu.message
                                voice.play(body)
                            }
                        } else {
                            focusManager.clearFocus()
                            excerpt = menu.message
                        }
                    }) else null,
                    onCopy = {
                        val text = menu.message.menuText()
                        if (text != null) copyChatText(context, text)
                        else Toast.makeText(context, "这条回复没有可复制的正文", Toast.LENGTH_SHORT).show()
                        bubbleMenu = null
                    },
                    onQuote = {
                        bubbleMenu = null
                        val next = if (inputEnabled) menu.message.menuText()?.let { appendDraftText(input, it) } else null
                        if (next != null) {
                            editDraft(next)
                            inputFocus.requestFocus()
                        } else {
                            Toast.makeText(context, "暂时无法引用这段文字，原草稿已保留", Toast.LENGTH_SHORT).show()
                        }
                    },
                    onResend = {
                        bubbleMenu = null
                        if (inputEnabled && menu.message.role == V2MessageRole.USER && menu.message.kind == "text") {
                            requestSend(menu.message.text, false)
                        } else {
                            Toast.makeText(context, "Agent 正在回复，稍后再重发", Toast.LENGTH_SHORT).show()
                        }
                    },
                )
            }
        }
    }
    if (discardConfirmOpen) {
        FluxConfirmDialog(
            title = "丢弃草稿？",
            message = "输入的内容还没有发送，返回后会丢失。",
            confirmLabel = "丢弃",
            dismissLabel = "继续编辑",
            onConfirm = {
                Log.i(FLUX_UX_LOG_TAG, "draft discarded by user len=${input.length}")
                discardConfirmOpen = false
                editDraft("")
                attachments.toList().forEach { onRemoveAttachment(it.id) }
                onBack()
            },
            onDismiss = {
                Log.i(FLUX_UX_LOG_TAG, "draft discard cancelled; keep editing")
                discardConfirmOpen = false
            },
        )
    }
    val reviewed = reviewedWork
    if (workOpen && liveWork != null) {
        ConversationWorkPanel(
            work = liveWork,
            busy = workBusy,
            stoppingRunId = stoppingRunId,
            onDismiss = { workOpen = false; reviewedWork = null },
            onRefresh = onRefreshWork,
            onReview = { reviewedWork = it },
            onOpenTrace = { workOpen = false; onOpenRunTrace(it) },
            onOpenTask = { workOpen = false; onOpenConversationSource(it) },
        )
    }
    if (reviewed != null) {
        if (liveWork == null || !reviewed.current(liveWork) || workBusy) {
            LaunchedEffect(reviewed) {
                reviewedWork = null
                Toast.makeText(context, "任务状态已更新，请重新核对", Toast.LENGTH_SHORT).show()
            }
        } else {
            val (title, message, label) = when (reviewed) {
                is ReviewedWork.Stop -> Triple(
                    "停止这一轮？",
                    "「${reviewed.label.take(60)}」\n只停止选中的运行。已写入的文件和已发出的请求不会撤销。",
                    "停止运行",
                )
                is ReviewedWork.Withdraw -> Triple(
                    "撤回排队消息？", "「${reviewed.label.take(60)}」\n当前运行不受影响。", "确认撤回",
                )
                is ReviewedWork.Resume -> Triple(
                    "恢复队列？", "设备将继续处理这段对话中暂停的消息。", "确认恢复",
                )
            }
            FluxConfirmDialog(
                title, message, label, "返回",
                onConfirm = {
                    if (reviewedWork === reviewed && !workBusy && reviewed.current(liveWork)) {
                        reviewedWork = null
                        workOpen = false
                        when (reviewed) {
                            is ReviewedWork.Stop -> onStopRun(reviewed.target)
                            is ReviewedWork.Withdraw -> onChangeQueue(reviewed.item.seq)
                            is ReviewedWork.Resume -> onChangeQueue(null)
                        }
                    }
                },
                onDismiss = { reviewedWork = null },
                destructive = reviewed !is ReviewedWork.Resume,
            )
        }
    }
    if (stopConfirmOpen && !locked && (work == null || swarm)) {
        FluxConfirmDialog(
            title = "停止本次运行？",
            message = if (swarm) "团队任务将一起停止。已写入的文件不会撤销。"
                else "任务创建后会请求停止。已发出的请求不会撤销。",
            confirmLabel = "停止运行",
            dismissLabel = "继续等待",
            onConfirm = {
                Log.i(FLUX_UX_LOG_TAG, "stop run confirmed by user")
                stopConfirmOpen = false
                onStopTask()
            },
            onDismiss = {
                Log.i(FLUX_UX_LOG_TAG, "stop run cancelled; keep waiting")
                stopConfirmOpen = false
            },
        )
    }
    }
}

/** 长按气泡后浮出的菜单目标：文案 + 锚点位置。 */
private data class BubbleMenuTarget(
    val message: V2Message,
    val left: Dp,
    val top: Dp,
)

@Composable
private fun BubbleMenuCard(
    canResend: Boolean,
    onSelectText: ((Boolean) -> Unit)?,
    onCopy: () -> Unit,
    onQuote: () -> Unit,
    onResend: () -> Unit,
) {
    Column(
        Modifier
            .width(146.dp)
            .clip(RoundedCornerShape(16.dp))
            .background(V2Colors.surface(.98f))
            .border(1.dp, V2Colors.ink(.09f), RoundedCornerShape(16.dp))
            .verticalScroll(rememberScrollState())
            .padding(4.dp),
        verticalArrangement = Arrangement.spacedBy(1.dp),
    ) {
        BubbleMenuItem(Icons.Outlined.ContentCopy, "复制", enabled = true, onClick = onCopy)
        BubbleMenuItem(Icons.Outlined.FormatQuote, "引用", enabled = true, onClick = onQuote)
        if (onSelectText != null) {
            BubbleMenuItem(Icons.Outlined.SelectAll, "选取文字", enabled = true) { onSelectText(false) }
            BubbleMenuItem(Icons.AutoMirrored.Outlined.VolumeUp, "朗读", enabled = true) { onSelectText(true) }
        } else if (canResend) {
            BubbleMenuItem(Icons.Outlined.Refresh, "重发", enabled = true, onClick = onResend)
        }
    }
}

@Composable
private fun BubbleMenuItem(icon: ImageVector, label: String, enabled: Boolean, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .v2Pressable(enabled = enabled, pressScale = .97f, onClick = onClick)
            .heightIn(min = 48.dp)
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            icon,
            null,
            tint = V2Colors.ink(if (enabled) .42f else .18f),
            modifier = Modifier.size(14.dp),
        )
        Spacer(Modifier.width(10.dp))
        Label(label, 12f, V2Colors.ink(if (enabled) .78f else .22f))
    }
}

@Composable
private fun ChatDateSeparator(time: String, epochSec: Long?) {
    Box(
        Modifier.fillMaxWidth().padding(top = 2.dp, bottom = 4.dp),
        contentAlignment = Alignment.Center,
    ) {
        Label("${chatDateLabel(epochSec)} $time", 10.5f, V2Colors.ink(.30f))
    }
}

/**
 * 消息日期标签：按设备本地时区比较，今天 / 昨天 / 具体日期。
 *
 * 时间戳缺失（历史演示数据）时退回「今天」，与原行为一致。
 */
internal fun chatDateLabel(
    epochSec: Long?,
    now: java.time.Instant = java.time.Instant.now(),
    zone: java.time.ZoneId = java.time.ZoneId.systemDefault(),
): String {
    if (epochSec == null) return "今天"
    val date = java.time.Instant.ofEpochSecond(epochSec).atZone(zone).toLocalDate()
    val today = now.atZone(zone).toLocalDate()
    return when (date) {
        today -> "今天"
        today.minusDays(1) -> "昨天"
        else -> date.format(
            java.time.format.DateTimeFormatter.ofPattern(
                if (date.year == today.year) "M月d日" else "yyyy年M月d日",
            ),
        )
    }
}

/** 新对话空态：一个图标 + 一句引导，等用户把需求说出来。 */
@Composable
private fun NewChatHero() {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.size(54.dp).clip(CircleShape).background(V2Colors.ink(.05f)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                Icons.Outlined.AutoAwesome,
                contentDescription = null,
                tint = V2Colors.ink(.34f),
                modifier = Modifier.size(24.dp),
            )
        }
        Spacer(Modifier.height(16.dp))
        Label("想让 Agent 做什么？", 21f, V2Colors.ink(.92f), FontWeight.Bold)
        Spacer(Modifier.height(8.dp))
        Label(
            "说说项目、贴一段报错，或直接描述想改哪里",
            12f,
            V2Colors.ink(.40f),
            textAlign = TextAlign.Center,
        )
    }
}

/** 对话末尾的待审核卡：一眼看到改了多少，点进去审核。 */
@Composable
private fun PendingChangesCard(
    count: Int,
    added: Int,
    removed: Int,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(18.dp)
    Row(
        Modifier
            .fillMaxWidth()
            .clip(shape)
            .background(V2Colors.surface)
            .border(1.dp, V2Colors.line, shape)
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier
                .size(40.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(V2Colors.amber500.copy(alpha = .16f)),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                Icons.Outlined.Description,
                contentDescription = null,
                tint = V2Colors.amber700,
                modifier = Modifier.size(19.dp),
            )
        }
        Spacer(Modifier.width(11.dp))
        Column(Modifier.weight(1f)) {
            Label("$count 个文件改动待审核", 14f, V2Colors.ink(.90f), FontWeight.SemiBold, maxLines = 1)
            Spacer(Modifier.height(2.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Label("+$added", 11.5f, V2Colors.emerald700, mono = true)
                Spacer(Modifier.width(6.dp))
                Label("−$removed", 11.5f, V2Colors.rose, mono = true)
            }
        }
        Label("去审核", 13f, V2Colors.ink(.86f), FontWeight.Medium)
        Icon(
            Icons.Outlined.KeyboardArrowRight,
            contentDescription = null,
            tint = V2Colors.ink(.55f),
            modifier = Modifier.size(17.dp),
        )
    }
}

/** 输入卡上的圆形发送钮：执行中就地变成停止。 */
@Composable
internal fun ChatSendButton(
    running: Boolean,
    sendEnabled: Boolean,
    stopping: Boolean,
    onSend: () -> Unit,
    onStop: () -> Unit,
) {
    // 停止请求已发出后按钮保持原位置、原尺寸，只是不再响应重复点击。
    val enabled = !stopping && (running || sendEnabled)
    val stopGuard = remember { StopTapGuard() }
    val background = when {
        stopping || running -> V2Colors.rose
        sendEnabled -> V2Colors.accent
        else -> V2Colors.ink(.12f)
    }
    // 外层 48dp 保证最小触摸目标，内层 38dp 保持原有视觉尺寸。
    Box(
        Modifier
            .size(48.dp)
            .testTag(V2ComposerTags.SEND)
            .clip(CircleShape)
            .clickable(enabled = enabled) {
                Log.i(
                    FLUX_UX_LOG_TAG,
                    "composer action tapped running=$running sendEnabled=$sendEnabled stopping=$stopping",
                )
                if (running) {
                    // 双击保护：700ms 内只认第一次，避免发出两个取消请求。
                    if (stopGuard.tryAccept(SystemClock.elapsedRealtime())) {
                        onStop()
                    } else {
                        Log.i(FLUX_UX_LOG_TAG, "stop tap ignored by debounce")
                    }
                } else {
                    onSend()
                }
            },
        contentAlignment = Alignment.Center,
    ) {
        Box(
            Modifier
                .size(38.dp)
                .clip(CircleShape)
                .background(background),
            contentAlignment = Alignment.Center,
        ) {
            when {
                stopping -> CircularProgressIndicator(
                    color = V2Colors.actionInk,
                    strokeWidth = 1.6.dp,
                    modifier = Modifier.size(14.dp),
                )
                running -> Box(
                    Modifier
                        .size(11.dp)
                        .clip(RoundedCornerShape(2.5.dp))
                        .background(V2Colors.actionInk),
                )
                else -> Icon(
                    Icons.Outlined.ArrowUpward,
                    contentDescription = "发送",
                    tint = if (sendEnabled) V2Colors.actionInk else V2Colors.ink(.32f),
                    modifier = Modifier.size(19.dp),
                )
            }
        }
    }
}

@Composable
private fun DecisionModeChip(text: String, selected: Boolean, onClick: () -> Unit) {
    // 实测原胶囊只有 40.5dp 高；外层补到 48dp，视觉不变，误触率下降。
    Box(
        Modifier
            .defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Box(
            Modifier
                .clip(RoundedCornerShape(999.dp))
                .background(if (selected) V2Colors.cyan500.copy(alpha = .14f) else V2Colors.surface(.45f))
                .border(
                    1.dp,
                    if (selected) V2Colors.accent.copy(alpha = .35f) else V2Colors.ink(.07f),
                    RoundedCornerShape(999.dp),
                )
                .padding(horizontal = 10.dp, vertical = 5.dp),
        ) {
            Label(
                text,
                9.5f,
                if (selected) V2Colors.cyan800 else V2Colors.ink(.42f),
                if (selected) FontWeight.Medium else FontWeight.Normal,
            )
        }
    }
}

@Composable
private fun HandoffBanner(device: String) {
    val text = buildAnnotatedString {
        withStyle(SpanStyle(fontWeight = FontWeight.Medium)) {
            append("已从 $device 接续")
        }
        append("：历史消息已同步，这里发出的内容会实时回传电脑端。")
    }
    Row(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp)
            .clip(RoundedCornerShape(12.dp))
            .background(V2Colors.cyan500.copy(alpha = .07f))
            .border(1.dp, V2Colors.accent.copy(alpha = .15f), RoundedCornerShape(12.dp))
            .padding(horizontal = 12.dp, vertical = 8.dp),
    ) {
        Icon(
            Icons.Outlined.Devices,
            null,
            tint = V2Colors.cyan800.copy(alpha = .7f),
            modifier = Modifier.padding(top = 1.dp).size(14.dp),
        )
        Spacer(Modifier.width(8.dp))
        androidx.compose.material3.Text(
            text = text,
            color = V2Colors.cyan800.copy(alpha = .85f),
            fontSize = 10.sp,
            lineHeight = 15.sp,
            modifier = Modifier.weight(1f),
        )
    }
}

@Composable
private fun ContextPromptCard(
    usage: TaskContextUsage,
    busy: Boolean,
    onContinue: () -> Unit,
    onNewChat: () -> Unit,
) {
    Column(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp)
            .clip(RoundedCornerShape(14.dp))
            .background(V2Colors.amber500.copy(alpha = .09f))
            .border(1.dp, V2Colors.amber500.copy(alpha = .26f), RoundedCornerShape(14.dp))
            .padding(horizontal = 12.dp, vertical = 10.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Outlined.History,
                null,
                tint = V2Colors.amber700,
                modifier = Modifier.size(13.dp),
            )
            Spacer(Modifier.width(6.dp))
            Label("上下文发送预算", 10.5f, V2Colors.amber700, weight = FontWeight.Medium)
            Spacer(Modifier.weight(1f))
            Label("已用 ${usage.percent}%", 9f, V2Colors.amber700, mono = true)
        }
        Spacer(Modifier.height(4.dp))
        Label(
            contextUsageHint(usage.level),
            9.5f,
            V2Colors.ink(.55f),
        )
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PromptAction(if (usage.windowTokens > 0) "压缩并继续聊" else "继续聊", primary = usage.windowTokens > 0, enabled = !busy, onClick = onContinue)
            PromptAction(
                if (busy) "处理中…" else "新建并带上下文",
                primary = usage.windowTokens <= 0,
                enabled = !busy,
                onClick = onNewChat,
            )
        }
    }
}

@Composable
private fun AssistantReferences(
    message: V2Message,
    onOpenTask: (String) -> Unit,
    onOpenSource: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    if (message.delegatedTaskId == null && message.delegationError == null &&
        message.conversationSources.isEmpty()
    ) return
    Column(
        modifier.fillMaxWidth().padding(top = 8.dp),
        verticalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        message.delegatedTaskId?.let { id ->
            Column(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
                    .background(V2Colors.surface).border(1.dp, V2Colors.line, RoundedCornerShape(12.dp))
                    .padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(5.dp),
            ) {
                message.delegatedDescription?.let { Label(it, 13f, maxLines = 3) }
                val route = listOfNotNull(message.delegatedAgent, message.delegatedModel).joinToString(" · ")
                if (route.isNotBlank()) Label(route, 11f, V2Colors.ink(.56f))
                PromptAction("查看已创建的任务", primary = false, enabled = true) { onOpenTask(id) }
            }
        }
        message.delegationError?.let { Label(it, 12f, V2Colors.rose) }
        if (message.conversationSources.isNotEmpty()) {
            Label("参考对话", 11f, V2Colors.ink(.55f))
            message.conversationSources.forEach { source ->
                Label(
                    source.title.ifBlank { "打开历史对话" },
                    13f, V2Colors.accent, maxLines = 2,
                    modifier = Modifier.fillMaxWidth().clickable { onOpenSource(source.taskId) }
                        .padding(vertical = 7.dp),
                )
            }
        }
    }
}

@Composable
private fun PromptAction(
    text: String,
    primary: Boolean,
    enabled: Boolean,
    onClick: () -> Unit,
) {
    Box(
        Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(if (primary) V2Colors.amber else V2Colors.surface(.58f))
            .border(
                1.dp,
                if (primary) Color.Transparent else V2Colors.ink(.10f),
                RoundedCornerShape(999.dp),
            )
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 7.dp),
    ) {
        Label(
            text,
            9.5f,
            if (primary) V2Colors.actionInk else V2Colors.ink(.55f),
            weight = FontWeight.Medium,
        )
    }
}

@Composable
private fun HandoffCard(message: V2Message) {
    var expanded by remember(message.text) { mutableStateOf(false) }
    val from = message.handoffFrom.ifBlank { "原 Agent" }
    val to = message.handoffTo.ifBlank { "新 Agent" }
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(V2Colors.amber.copy(alpha = .07f))
            .border(1.dp, V2Colors.amber.copy(alpha = .22f), RoundedCornerShape(14.dp))
            .clickable { expanded = !expanded }
            .padding(horizontal = 13.dp, vertical = 11.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Outlined.Refresh,
                null,
                tint = V2Colors.amber700,
                modifier = Modifier.size(13.dp),
            )
            Spacer(Modifier.width(6.dp))
            Label("Agent 交接", 10f, V2Colors.amber700, weight = FontWeight.Medium, mono = true)
            Spacer(Modifier.weight(1f))
            Label(if (expanded) "收起" else "展开", 9f, V2Colors.amber700)
        }
        Spacer(Modifier.height(5.dp))
        Label("$from → $to", 11.5f, V2Colors.ink(.82f), weight = FontWeight.Medium, maxLines = 1)
        Spacer(Modifier.height(4.dp))
        Label(
            message.text,
            10.5f,
            V2Colors.ink(.58f),
            maxLines = if (expanded) Int.MAX_VALUE else 4,
        )
        Spacer(Modifier.height(4.dp))
        Label(
            "下一轮由 $to 按这张卡接手 · ${message.time}",
            8.5f,
            V2Colors.ink(.26f),
        )
    }
}

@Composable
private fun HandoffPreviewCard(text: String) {
    var expanded by remember(text) { mutableStateOf(false) }
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(V2Colors.cyan500.copy(alpha = .06f))
            .border(1.dp, V2Colors.cyan500.copy(alpha = .18f), RoundedCornerShape(14.dp))
            .clickable { expanded = !expanded }
            .padding(horizontal = 13.dp, vertical = 11.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Outlined.History,
                null,
                tint = V2Colors.cyan700,
                modifier = Modifier.size(13.dp),
            )
            Spacer(Modifier.width(6.dp))
            Label("交接上下文", 10f, V2Colors.cyan800, weight = FontWeight.Medium, mono = true)
            Spacer(Modifier.weight(1f))
            Label(if (expanded) "收起" else "展开", 9f, V2Colors.cyan700)
        }
        Spacer(Modifier.height(5.dp))
        Label(
            text,
            10.5f,
            V2Colors.ink(.58f),
            maxLines = if (expanded) Int.MAX_VALUE else 3,
        )
    }
}

@Composable
private fun MessageRow(
    message: V2Message,
    run: TaskRunSummary? = null,
    agentName: String = "",
    showAgentHeader: Boolean = true,
    onOpenRunTrace: (String) -> Unit = {},
    onOpenUrl: (String) -> Unit = {},
    onOpenDesign: (String) -> Unit = {},
    /** 产物卡片：页面 / 文档点开进入 ArtifactDetail。 */
    onOpenArtifact: (String) -> Unit = {},
    /** 生成式卡片的动作先在本地预览。 */
    onSend: (String) -> Unit = {},
    /** 长按气泡：回传消息与气泡在根容器中的位置，用于浮出复制/引用/重发菜单。 */
    onLongPress: (V2Message, Rect) -> Unit = { _, _ -> },
    /** 安全输入卡片提交：messageId 是卡片消息本身，value 是用户粘贴的密钥。 */
    onSubmitSecureInput: (String, String) -> Unit = { _, _ -> },
    secureInputBusy: Boolean = false,
) {
    var bubbleBounds by remember { mutableStateOf(Rect.Zero) }
    val secureCard = message.secureInputCard
    if (message.kind == "secure_input" && secureCard != null) {
        SecureInputMessage(
            message = message,
            card = secureCard,
            busy = secureInputBusy,
            onOpenUrl = onOpenUrl,
            onAction = onSend,
            onSubmit = { value -> onSubmitSecureInput(secureCard.messageId, value) },
        )
        return
    }
    if (message.kind == "design_card" && message.designCard != null) {
        // Agent 通过 design.share 写入的设计稿卡片：点开进原生画布，不套普通文字气泡
        DesignCardMessage(message.designCard, message.time) { onOpenDesign(message.designCard.id) }
        return
    }
    if (message.kind == "artifact_card" && message.artifactCard != null) {
        // Agent 通过 artifact.publish 发布的页面 / 文档：点开进产物详情
        ArtifactCardMessage(message.artifactCard, message.time) {
            onOpenArtifact(message.artifactCard.id)
        }
        return
    }
    if ((message.kind == "widget_card" || message.kind == "generative_card") && message.widgetCard != null) {
        GenerativeWidgetCardMessage(message.widgetCard, message.time)
        return
    }
    if (message.kind == "plan_card" && message.planCard != null) {
        // Plan 模式产出的实施计划：独立白卡，点标题展开步骤
        PlanCardMessage(message.planCard, message.time)
        return
    }
    if (message.kind == "decision_result" && message.approvalCard != null) {
        // 审批已有结论：只留一行结果，不再给按钮
        ApprovalResultRow(message.approvalCard, message.time)
        return
    }
    if (message.kind == "decision" && message.approvalCard != null) {
        // 当前待处理的审批已由时间线渲染。
        ApprovalResultRow(message.approvalCard, message.time)
        return
    }
    if (message.kind == "handoff") {
        // 切换 Agent 交接卡仅用于后端上下文传递，不在前端展示
        return
    }
    if (message.kind == "attachments") {
        // 历史附件：渲染成一排文件 chip，不套普通文字气泡
        Box(Modifier.fillMaxWidth()) {
            Row(
                Modifier
                    .align(Alignment.CenterEnd)
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                message.attachments.forEach { file ->
                    AttachmentChip(name = file.name, size = file.size)
                }
                Label(message.time, 8.5f, V2Colors.ink(.22f), modifier = Modifier.padding(start = 4.dp))
            }
        }
        return
    }
    when (message.role) {
        V2MessageRole.SYSTEM -> {
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                Label(
                    message.text,
                    9f,
                    V2Colors.ink(.24f),
                    mono = true,
                    modifier = Modifier.padding(vertical = 2.dp),
                )
            }
        }
        V2MessageRole.AGENT -> {
            Column(Modifier.fillMaxWidth().padding(end = 20.dp)) {
                if (showAgentHeader) {
                    ChatAgentHeader(agentName) { bounds -> onLongPress(message, bounds) }
                    Spacer(Modifier.height(8.dp))
                }
                Column(Modifier.fillMaxWidth().padding(start = 30.dp)) {
                    if (run != null) {
                        RunDurationRow(run) { onOpenRunTrace(run.runId) }
                    }
                    RichMessageBody(message.text, onOpenUrl = onOpenUrl, onAction = onSend)
                }
            }
        }
        V2MessageRole.USER -> {
            val shape = RoundedCornerShape(20.dp)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                Column(
                    Modifier
                        .widthIn(max = 320.dp)
                        .clip(shape)
                        .background(V2Colors.accentBg)
                        .onGloballyPositioned { bubbleBounds = it.boundsInRoot() }
                        .v2CombinedPressable(
                            pressScale = .98f,
                            onLongClick = { onLongPress(message, bubbleBounds) },
                        ) {}
                        .padding(horizontal = 16.dp, vertical = 13.dp),
                ) {
                    Label(message.text, 15f, V2Colors.ink)
                }
            }
        }
    }
}

@Composable
private fun ChatAgentHeader(agentName: String, onOpenMenu: ((Rect) -> Unit)? = null) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Box(
            Modifier
                .size(22.dp)
                .clip(RoundedCornerShape(7.dp))
                .background(V2Colors.accent),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                Icons.Outlined.AutoAwesome,
                contentDescription = null,
                tint = V2Colors.actionInk,
                modifier = Modifier.size(12.dp),
            )
        }
        Spacer(Modifier.width(8.dp))
        Label(
            agentName.ifBlank { "Agent" }, 12f, V2Colors.ink(.58f),
            modifier = Modifier.weight(1f), maxLines = 1,
        )
        if (onOpenMenu != null) {
            var bounds by remember { mutableStateOf(Rect.Zero) }
            Box(
                Modifier.size(44.dp)
                    .onGloballyPositioned { bounds = it.boundsInRoot() }
                    .clickable(onClick = { onOpenMenu(bounds) }),
                contentAlignment = Alignment.Center,
            ) {
                Icon(Icons.Outlined.MoreHoriz, "回复操作", Modifier.size(17.dp), tint = V2Colors.ink(.55f))
            }
        }
    }
}

private fun copyChatText(context: Context, text: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
    clipboard.setPrimaryClip(ClipData.newPlainText("消息", text))
    Toast.makeText(context, "已复制", Toast.LENGTH_SHORT).show()
}

/**
 * 安全输入卡片：助手先给一段说明（普通气泡），下面跟一张钥匙卡。
 *
 * 用户填的密钥只进本机密钥库，不会写进对话消息；提交后卡片锁成「已安全存储」。
 */
@Composable
private fun SecureInputMessage(
    message: V2Message,
    card: V2SecureInputCard,
    busy: Boolean,
    onOpenUrl: (String) -> Unit,
    onAction: (String) -> Unit,
    onSubmit: (String) -> Unit,
) {
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (message.text.isNotBlank()) {
            val shape = RoundedCornerShape(16.dp, 16.dp, 16.dp, 6.dp)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Start) {
                Column(
                    Modifier
                        .widthIn(max = 344.dp)
                        .clip(shape)
                        .background(V2Colors.surface(.75f))
                        .innerGlow(shape)
                        .border(1.dp, V2Colors.ink(.08f), shape)
                        .padding(horizontal = 14.dp, vertical = 11.dp),
                ) {
                    RichMessageBody(message.text, onOpenUrl = onOpenUrl, onAction = onAction)
                }
            }
        }
        SecureInputCardBody(card, message.time, busy, onSubmit)
    }
}

@Composable
private fun SecureInputCardBody(
    card: V2SecureInputCard,
    time: String,
    busy: Boolean,
    onSubmit: (String) -> Unit,
) {
    var value by remember(card.messageId) { mutableStateOf("") }
    var visible by remember(card.messageId) { mutableStateOf(false) }
    val shape = RoundedCornerShape(18.dp)
    Column(
        Modifier
            .fillMaxWidth()
            .clip(shape)
            .background(V2Colors.surface(.84f))
            .border(1.dp, V2Colors.accent.copy(alpha = .20f), shape)
            .padding(12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier
                    .size(30.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(V2Colors.accent.copy(alpha = .12f)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(Icons.Outlined.VpnKey, null, tint = V2Colors.accent, modifier = Modifier.size(15.dp))
            }
            Spacer(Modifier.width(9.dp))
            Label(
                "密钥",
                10.5f,
                V2Colors.ink(.55f),
                weight = FontWeight.SemiBold,
                modifier = Modifier.weight(1f),
            )
            Label(time, 8.5f, V2Colors.ink(.22f), mono = true)
        }
        Spacer(Modifier.height(10.dp))
        Label(card.title, 17f, V2Colors.ink(.90f), weight = FontWeight.SemiBold)
        if (card.description.isNotBlank()) {
            Spacer(Modifier.height(3.dp))
            Label(card.description, 11f, V2Colors.ink(.45f))
        }
        Spacer(Modifier.height(10.dp))
        if (card.stored) {
            // 已存储：不再收集输入，只留掩码与一句「不会再展示」
            Box(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(12.dp))
                    .background(V2Colors.ink(.04f))
                    .border(1.dp, V2Colors.ink(.08f), RoundedCornerShape(12.dp))
                    .padding(horizontal = 12.dp, vertical = 11.dp),
            ) {
                Label(card.keyHint.ifBlank { "已保存" }, 13f, V2Colors.ink(.55f), mono = true)
            }
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(Icons.Outlined.Lock, null, tint = V2Colors.ink(.34f), modifier = Modifier.size(11.dp))
                Spacer(Modifier.width(5.dp))
                Label("已安全存储，绝不会展示给你的", 9.5f, V2Colors.ink(.38f), mono = true)
            }
        } else {
            val fieldShape = RoundedCornerShape(12.dp)
            Row(
                Modifier
                    .fillMaxWidth()
                    .clip(fieldShape)
                    .background(V2Colors.ink(.04f))
                    .border(1.dp, V2Colors.ink(.08f), fieldShape)
                    .padding(start = 12.dp, end = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(Modifier.weight(1f)) {
                    if (value.isEmpty()) {
                        Label(card.placeholder, 13f, V2Colors.ink(.30f))
                    }
                    BasicTextField(
                        value = value,
                        onValueChange = { value = it },
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 11.dp),
                        textStyle = TextStyle(fontSize = 13.sp, color = V2Colors.ink(.86f)),
                        cursorBrush = SolidColor(V2Colors.accent),
                        visualTransformation = if (visible) {
                            VisualTransformation.None
                        } else {
                            PasswordVisualTransformation()
                        },
                        keyboardOptions = KeyboardOptions(
                            keyboardType = KeyboardType.Password,
                            imeAction = ImeAction.Done,
                        ),
                        singleLine = true,
                    )
                }
                Box(
                    Modifier
                        .size(36.dp)
                        .clip(CircleShape)
                        .clickable { visible = !visible },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        if (visible) Icons.Outlined.VisibilityOff else Icons.Outlined.Visibility,
                        contentDescription = if (visible) "隐藏密钥" else "显示密钥",
                        tint = V2Colors.ink(.42f),
                        modifier = Modifier.size(16.dp),
                    )
                }
            }
            Spacer(Modifier.height(10.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                val enabled = value.isNotBlank() && !busy
                Box(
                    Modifier
                        .clip(RoundedCornerShape(10.dp))
                        .background(if (enabled) V2Colors.accent else V2Colors.ink(.10f))
                        .clickable(enabled = enabled) { onSubmit(value.trim()) }
                        .padding(horizontal = 20.dp, vertical = 8.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Label(
                        if (busy) "保存中…" else "保存",
                        10.5f,
                        if (enabled) V2Colors.actionInk else V2Colors.ink(.38f),
                        weight = FontWeight.Medium,
                    )
                }
            }
            Spacer(Modifier.height(4.dp))
            Label("密钥只进密钥库，不写入对话上下文", 8.5f, V2Colors.ink(.30f), mono = true)
        }
    }
}

/**
 * 设计稿卡片：Agent 通过 design.share 写入对话。
 *
 * 卡片本身是完整宽度的「白卡 + 小画布预览」，点开进入原生画布（不是 HTML 预览）；
 * 小画布只渲染消息载荷带回的第一屏节点子集，和设计列表缩略图同一条绘制路径。
 */
@Composable
private fun DesignCardMessage(card: V2DesignCard, time: String, onClick: () -> Unit) {
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(V2Colors.surface(.80f))
            .border(1.dp, V2Colors.ink(.08f), RoundedCornerShape(18.dp))
            .clickable(onClick = onClick)
            .padding(12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier
                    .size(34.dp)
                    .clip(RoundedCornerShape(11.dp))
                    .background(V2Colors.accent.copy(alpha = .12f)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    Icons.Outlined.ShowChart,
                    contentDescription = null,
                    tint = V2Colors.accent,
                    modifier = Modifier.size(17.dp),
                )
            }
            Spacer(Modifier.width(9.dp))
            Column(Modifier.weight(1f)) {
                Label(card.name, 13f, V2Colors.ink(.94f), FontWeight.SemiBold, maxLines = 1)
                val subtitle = listOf(card.project, card.description)
                    .filter { it.isNotBlank() }
                    .joinToString(" · ")
                if (subtitle.isNotBlank()) {
                    Spacer(Modifier.height(2.dp))
                    Label(subtitle, 9f, V2Colors.ink(.42f), maxLines = 1)
                }
            }
            Spacer(Modifier.width(8.dp))
            Row(
                Modifier
                    .clip(RoundedCornerShape(9.dp))
                    .background(V2Colors.accent)
                    .padding(horizontal = 9.dp, vertical = 5.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Label("点开预览", 9f, V2Colors.actionInk, FontWeight.SemiBold)
            }
        }
        Spacer(Modifier.height(9.dp))
        DesignMiniPreview(
            modifier = Modifier
                .fillMaxWidth()
                .height(150.dp),
            preview = card.preview,
            bg = card.bg,
        )
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Label(
                "${card.screenCount} 画板 · ${card.layerCount} 图层",
                9f,
                V2Colors.ink(.52f),
                mono = true,
            )
            Spacer(Modifier.weight(1f))
            Label("v${card.version} · $time", 8.5f, V2Colors.ink(.26f), mono = true)
        }
    }
}

/**
 * Artifact 卡片：Agent 通过 artifact.publish 把页面 / 文档发布进对话。
 *
 * 正文内容留在产物详情里，卡片只展示类型、标题、摘要与「已发布」状态；
 * 点开进入 ArtifactDetail。产物默认私有，所以这里也不出现任何分享链接。
 */
@Composable
private fun ArtifactCardMessage(card: V2ArtifactCard, time: String, onClick: () -> Unit) {
    val doc = card.type == "doc"
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(V2Colors.surface(.80f))
            .border(1.dp, V2Colors.ink(.08f), RoundedCornerShape(18.dp))
            .clickable(onClick = onClick)
            .padding(12.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier
                    .size(34.dp)
                    .clip(RoundedCornerShape(11.dp))
                    .background(V2Colors.accent.copy(alpha = .12f)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    if (doc) Icons.Outlined.Description else Icons.Outlined.Language,
                    contentDescription = null,
                    tint = V2Colors.accent,
                    modifier = Modifier.size(17.dp),
                )
            }
            Spacer(Modifier.width(9.dp))
            Column(Modifier.weight(1f)) {
                Label(card.title, 13f, V2Colors.ink(.94f), FontWeight.SemiBold, maxLines = 1)
                Spacer(Modifier.height(2.dp))
                val kind = if (doc) "文档" else "页面"
                val version = if (card.version > 0) " · v${card.version}" else ""
                Label("$kind$version", 9f, V2Colors.ink(.42f), maxLines = 1)
            }
            Spacer(Modifier.width(8.dp))
            Row(
                Modifier
                    .clip(RoundedCornerShape(9.dp))
                    .background(V2Colors.accent.copy(alpha = .14f))
                    .padding(horizontal = 9.dp, vertical = 5.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Label("已发布", 9f, V2Colors.accent, FontWeight.SemiBold)
            }
        }
        val subtitle = card.summary.ifBlank { card.description }
        if (subtitle.isNotBlank()) {
            Spacer(Modifier.height(9.dp))
            Label(subtitle, 10f, V2Colors.ink(.56f), maxLines = 3)
        }
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Label("产物默认私有，仅你可见", 8.5f, V2Colors.ink(.30f), mono = true)
            Spacer(Modifier.weight(1f))
            Label("点开查看 · $time", 8.5f, V2Colors.ink(.26f), mono = true)
        }
    }
}

/**
 * 历史轮次的执行过程入口，点开查看已保存的执行轨迹。
 * 失败/取消的轮次用对应颜色标注，避免把失败误读成正常耗时。
 */
@Composable
private fun RunDurationRow(run: TaskRunSummary, onClick: () -> Unit) {
    if (run.wasInterrupted) {
        InterruptedRunCard(run, onOpenTrace = onClick)
        Spacer(Modifier.height(10.dp))
        return
    }
    val tone = V2Colors.ink(.58f)
    val steps = run.commands + run.filesRead + run.filesChanged
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Start) {
        Row(
            Modifier
                .clip(RoundedCornerShape(999.dp))
                .background(V2Colors.surface)
                .border(1.dp, V2Colors.line, RoundedCornerShape(999.dp))
                .clickable(onClick = onClick)
                .padding(start = 12.dp, end = 10.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                Icons.Outlined.Timer,
                contentDescription = null,
                tint = tone.copy(alpha = .8f),
                modifier = Modifier.size(13.dp),
            )
            Spacer(Modifier.width(6.dp))
            Label(
                if (steps > 0) {
                    "执行过程 · $steps 项 · ${formatRunDuration(run.durationMs)}"
                } else {
                    "执行过程 · ${formatRunDuration(run.durationMs)}"
                },
                12f,
                tone,
            )
            Spacer(Modifier.width(4.dp))
            Icon(
                Icons.Outlined.KeyboardArrowRight,
                contentDescription = "执行详情",
                tint = tone.copy(alpha = .6f),
                modifier = Modifier.size(15.dp),
            )
        }
    }
    Spacer(Modifier.height(10.dp))
}

/** 耗时展示：1 分 10 秒 → 「1分10秒」；不足 1 秒单独说明，避免显示成 0 秒。 */
internal fun formatRunDuration(durationMs: Long?): String {
    if (durationMs == null || durationMs < 0) return "—"
    val totalSeconds = durationMs / 1000
    if (totalSeconds < 1) return "不到 1 秒"
    val minutes = totalSeconds / 60
    val seconds = totalSeconds % 60
    return if (minutes > 0) "${minutes}分${seconds}秒" else "${seconds}秒"
}

// ------------------------------------------------------------------ 附件

private val PINNED_CREATION_REGEX = Regex("""^(.+)-v(\d+)\.(md|html|svg)$""", RegexOption.IGNORE_CASE)

/** 检查聊天气泡里固定版本的作品附件是否有更新版本，供「有新版」一键重引。 */
internal fun findNewerCreationForAttachment(
    fileName: String,
    creations: List<Artifact>?,
): Artifact? {
    if (creations.isNullOrEmpty()) return null
    val match = PINNED_CREATION_REGEX.matchEntire(fileName.trim()) ?: return null
    val title = match.groupValues[1]
    val pinnedVersion = match.groupValues[2].toIntOrNull() ?: return null
    return creations.firstOrNull {
        it.title.trim() == title && it.version > pinnedVersion
    }
}

/** 共用的「+」按钮：点开选择附件来源（相机 / 图片 / 文件 / 创作 / 转发对话）。 */
@Composable
internal fun AttachmentPickerButton(
    enabled: Boolean,
    draftKey: String?,
    onPicked: (List<Uri>) -> Unit,
    onDictate: (() -> Unit)? = null,
    onUndoDictation: (() -> Unit)? = null,
    /** 非空时菜单里出现「创作」，由页面弹出创作分区面板（文档 / 设计稿 / 页面）。 */
    onPickCreation: (() -> Unit)? = null,
    /** 非空时菜单里出现「转发对话」，由页面弹出对话列表选择转发上下文。 */
    onPickForwardTask: (() -> Unit)? = null,
    onDelegate: (() -> Unit)? = null,
    swarmId: String? = null,
    onSwarm: (Boolean) -> Unit = {},
) {
    val context = LocalContext.current
    val inbox = LocalDraftInbox.current
    val token = remember(draftKey, enabled, inbox?.routeToken) { Any() }
    var menuOpen by remember(token) { mutableStateOf(false) }
    var waitingFor by remember { mutableStateOf<Any?>(null) }
    val menuEnabled = waitingFor == null && (enabled || onDictate != null)
    fun isCurrent() = enabled && (inbox == null || inbox.isCurrent(draftKey))
    fun accept(uris: List<Uri>, camera: Boolean = false) {
        val active = waitingFor === token && isCurrent()
        waitingFor = null
        if (!active || uris.isEmpty()) return
        val files = uris.distinct().filter {
            it.scheme == "content" && !it.authority.isNullOrBlank() &&
                (camera || it.authority != "${context.packageName}.fileprovider")
        }
        if (files.isNotEmpty()) onPicked(files)
        if (files.size < uris.distinct().size) {
            Toast.makeText(context, "有文件无法读取，请从系统文件列表重新选择", Toast.LENGTH_SHORT).show()
        }
    }
    fun launchPicker(block: () -> Unit) {
        if (waitingFor != null || !isCurrent()) return
        waitingFor = token
        try {
            block()
        } catch (_: RuntimeException) {
            waitingFor = null
            Toast.makeText(context, "无法打开对应的系统应用，原草稿已保留", Toast.LENGTH_SHORT).show()
        }
    }
    var cameraTarget by remember { mutableStateOf<Uri?>(null) }
    val cameraLauncher = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { saved ->
        val target = cameraTarget
        cameraTarget = null
        accept(if (saved) listOfNotNull(target) else emptyList(), camera = true)
    }
    val imageLauncher = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        accept(listOfNotNull(uri))
    }
    val fileLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        accept(uris)
    }

    // 拍照落盘到私有目录，经 FileProvider 交给相机应用写入
    fun launchCamera() {
        val dir = File(context.filesDir, "camera").apply { mkdirs() }
        val file = File(dir, "camera-${System.currentTimeMillis()}.jpg")
        val uri = runCatching {
            FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file)
        }.getOrNull()
        if (uri == null) {
            Toast.makeText(context, "无法准备拍照文件", Toast.LENGTH_SHORT).show()
            return
        }
        launchPicker {
            cameraTarget = uri
            try {
                cameraLauncher.launch(uri)
            } catch (error: RuntimeException) {
                cameraTarget = null
                throw error
            }
        }
    }

    Box {
        // 外层 48dp 保证最小触摸目标，内层 32dp 保持原有视觉尺寸。
        Box(
            Modifier
                .size(48.dp)
                .testTag(V2ComposerTags.ATTACH)
                .clip(RoundedCornerShape(12.dp))
                .clickable(enabled = menuEnabled) {
                    Log.i(FLUX_UX_LOG_TAG, "attachment menu opened enabled=$enabled")
                    menuOpen = true
                },
            contentAlignment = Alignment.Center,
        ) {
            Box(
                Modifier
                    .size(32.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(V2Colors.surface(.55f))
                    .border(1.dp, V2Colors.ink(.08f), RoundedCornerShape(10.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    Icons.Outlined.Add,
                    contentDescription = if (enabled) "添加附件" else "更多输入方式",
                    tint = if (menuEnabled) V2Colors.cyan700 else V2Colors.ink(.25f),
                    modifier = Modifier.size(17.dp),
                )
            }
        }
        FluxPickerMenu(
            expanded = menuOpen,
            onDismissRequest = { menuOpen = false },
            width = 200.dp,
            testTag = "v2_chat_plus_menu",
        ) {
            if (onDictate != null) {
                FluxMenuRow(icon = Icons.Outlined.Mic, label = "系统语音输入") {
                    menuOpen = false
                    onDictate()
                }
            }
            if (onUndoDictation != null) {
                FluxMenuRow(icon = Icons.AutoMirrored.Outlined.Undo, label = "撤销上次听写") {
                    menuOpen = false
                    onUndoDictation()
                }
            }
            // A text-only menu must never re-enable uploads, delegation or team actions.
            if (!enabled) return@FluxPickerMenu
            swarmId?.let { TeamModeMenuItem(it, onSwarm) { menuOpen = false } }
            FluxMenuRow(icon = Icons.Outlined.PhotoCamera, label = "相机") {
                menuOpen = false
                launchCamera()
            }
            FluxMenuRow(icon = Icons.Outlined.Image, label = "图片") {
                menuOpen = false
                launchPicker {
                    imageLauncher.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                }
            }
            FluxMenuRow(
                icon = Icons.Outlined.FolderOpen, label = "文件",
                trailing = { Label("本机与云盘", 11f, V2Colors.ink(.62f)) },
            ) {
                menuOpen = false
                launchPicker { fileLauncher.launch(arrayOf("*/*")) }
            }
            val pickCreation = onPickCreation
            if (pickCreation != null) {
                FluxMenuRow(icon = Icons.Outlined.DesignServices, label = "创作") {
                    menuOpen = false
                    pickCreation()
                }
            }
            onDelegate?.let { choose ->
                FluxMenuRow(icon = Icons.Outlined.Forum, label = "派给已有对话") {
                    menuOpen = false
                    choose()
                }
            }
            val pickForward = onPickForwardTask
            if (pickForward != null) {
                FluxMenuRow(icon = Icons.Outlined.Forum, label = "转发对话") {
                    menuOpen = false
                    pickForward()
                }
            }
        }
    }
}

/** 从 Flux 设计工作室挑一份设计稿作为附件：选中后由页面导出 SVG 走上传通道。 */
@Composable
private fun DesignPickSheet(
    designs: List<DesignSummary>,
    loading: Boolean,
    onPick: (DesignSummary) -> Unit,
    onDismiss: () -> Unit,
) {
    SheetFrame(onDismiss = onDismiss, maxHeightFraction = .72f) {
        SheetHeader(
            title = "设计稿",
            subtitle = "选一份稿子，会导出 SVG 随下一条消息发出",
            onClose = onDismiss,
        )
        Column(
            Modifier
                .weight(1f, fill = false)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            when {
                loading && designs.isEmpty() -> Label(
                    "正在读取设计稿…",
                    10.5f,
                    V2Colors.ink(.40f),
                    modifier = Modifier.padding(vertical = 18.dp),
                )

                designs.isEmpty() -> Label(
                    "还没有设计稿，先去设计工作室建一份",
                    10.5f,
                    V2Colors.ink(.40f),
                    modifier = Modifier.padding(vertical = 18.dp),
                )

                else -> designs.forEach { design ->
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(14.dp))
                            .background(V2Colors.surface(.72f))
                            .border(1.dp, V2Colors.line, RoundedCornerShape(14.dp))
                            .clickable { onPick(design) }
                            .padding(horizontal = 13.dp, vertical = 11.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            Icons.Outlined.DesignServices,
                            null,
                            tint = V2Colors.cyan700,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.width(9.dp))
                        Column(Modifier.weight(1f)) {
                            Label(
                                design.name.ifBlank { "未命名设计稿" },
                                11.5f,
                                V2Colors.ink(.80f),
                                maxLines = 1,
                            )
                            Label(
                                "${design.screenCount} 屏 · ${design.layerCount} 图层",
                                8.5f,
                                V2Colors.ink(.34f),
                                mono = true,
                            )
                        }
                    }
                }
            }
        }
    }
}

/** 从创作分区选择文档 / 设计稿 / 页面作为附件发送。 */
@Composable
private fun CreationPickSheet(
    items: List<Artifact>,
    loading: Boolean,
    onPick: (Artifact) -> Unit,
    onDismiss: () -> Unit,
) {
    var filter by remember { mutableStateOf("all") }
    var query by remember { mutableStateOf("") }
    val filtered = remember(items, filter, query) {
        searchCreations(items, query).filter { filter == "all" || it.type == filter }
    }
    SheetFrame(onDismiss = onDismiss, maxHeightFraction = .76f) {
        SheetHeader(
            title = "创作",
            subtitle = "可选 ${filtered.size} 件",
            onClose = onDismiss,
        )
        Box(Modifier.padding(horizontal = 16.dp)) { CreationSearch(query) { query = it } }
        Row(
            Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 16.dp, vertical = 4.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            listOf(
                "all" to "全部",
                "doc" to "文档",
                "design" to "设计稿",
                "page" to "页面",
            ).forEach { (key, label) ->
                val selected = filter == key
                Box(
                    Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(if (selected) V2Colors.cyan700.copy(alpha = .14f) else V2Colors.surface(.72f))
                        .border(
                            1.dp,
                            if (selected) V2Colors.cyan700.copy(alpha = .45f) else V2Colors.line,
                            RoundedCornerShape(999.dp),
                        )
                        .clickable { filter = key }
                        .padding(horizontal = 12.dp, vertical = 6.dp),
                ) {
                    Label(
                        label,
                        10.5f,
                        if (selected) V2Colors.cyan800 else V2Colors.ink(.60f),
                        FontWeight.Medium,
                    )
                }
            }
        }
        Spacer(Modifier.height(6.dp))
        Column(
            Modifier
                .weight(1f, fill = false)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            when {
                loading && items.isEmpty() -> Label(
                    "加载中…",
                    10.5f,
                    V2Colors.ink(.40f),
                    modifier = Modifier.padding(vertical = 18.dp),
                )
                filtered.isEmpty() -> Label(
                    "暂无内容",
                    10.5f,
                    V2Colors.ink(.40f),
                    modifier = Modifier.padding(vertical = 18.dp),
                )
                else -> filtered.forEach { artifact ->
                    val (icon, typeLabel) = when (artifact.type) {
                        "design" -> Icons.Outlined.DesignServices to "设计稿"
                        "page" -> Icons.Outlined.Language to "页面"
                        else -> Icons.Outlined.Description to "文档"
                    }
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(14.dp))
                            .background(V2Colors.surface(.72f))
                            .border(1.dp, V2Colors.line, RoundedCornerShape(14.dp))
                            .clickable { onPick(artifact) }
                            .padding(horizontal = 13.dp, vertical = 11.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            icon,
                            null,
                            tint = V2Colors.cyan700,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.width(9.dp))
                        Column(Modifier.weight(1f)) {
                            Label(
                                artifact.title.ifBlank { typeLabel },
                                11.5f,
                                V2Colors.ink(.82f),
                                maxLines = 1,
                            )
                            Label(
                                if (artifact.type == "design") "$typeLabel · ${artifact.screenCount} 屏" else "$typeLabel · v${artifact.version}",
                                8.5f,
                                V2Colors.ink(.38f),
                            )
                        }
                    }
                }
            }
            Spacer(Modifier.height(18.dp))
        }
    }
}

/** 选择另一条对话，把它的上下文转发给当前对话阅读。 */
@Composable
private fun ForwardTaskPickSheet(
    tasks: List<Task>,
    delegate: Boolean = false,
    onPick: (Task) -> Unit,
    onDismiss: () -> Unit,
) {
    SheetFrame(onDismiss = onDismiss, maxHeightFraction = .76f) {
        SheetHeader(
            title = if (delegate) "派给已有对话" else "转发对话",
            subtitle = if (delegate) "选择执行对话，运行时会排队等待。" else "生成脱敏记录附件，供 Agent 按需查阅。发送前请确认分享范围。",
            onClose = onDismiss,
        )
        Column(
            Modifier
                .weight(1f, fill = false)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (tasks.isEmpty()) {
                Label(
                    if (delegate) "暂无符合条件的普通对话" else "暂无可转发的对话",
                    10.5f,
                    V2Colors.ink(.40f),
                    modifier = Modifier.padding(vertical = 18.dp),
                )
            } else {
                tasks.forEach { task ->
                    val title = task.description.trim().lineSequence().firstOrNull()?.take(48)
                        ?.ifBlank { null } ?: task.id.take(8)
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(14.dp))
                            .background(V2Colors.surface(.72f))
                            .border(1.dp, V2Colors.line, RoundedCornerShape(14.dp))
                            .clickable { onPick(task) }
                            .padding(horizontal = 13.dp, vertical = 11.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            Icons.Outlined.Forum,
                            null,
                            tint = V2Colors.cyan700,
                            modifier = Modifier.size(16.dp),
                        )
                        Spacer(Modifier.width(9.dp))
                        Column(Modifier.weight(1f)) {
                            Label(
                                title,
                                11.5f,
                                V2Colors.ink(.82f),
                                maxLines = 1,
                            )
                        }
                    }
                }
            }
            Spacer(Modifier.height(18.dp))
        }
    }
}

/** 附件 chip：文件名 + 大小；[onRemove] 非空时右侧带 ×。 */
@Composable
internal fun AttachmentChip(
    name: String,
    size: Long,
    onRemove: (() -> Unit)? = null,
) {
    Row(
        Modifier
            .clip(RoundedCornerShape(10.dp))
            .background(V2Colors.cyan500.copy(alpha = .08f))
            .border(1.dp, V2Colors.accent.copy(alpha = .18f), RoundedCornerShape(10.dp))
            .padding(start = 8.dp, end = if (onRemove != null) 4.dp else 8.dp, top = 4.dp, bottom = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Outlined.Description,
            null,
            tint = V2Colors.cyan700.copy(alpha = .75f),
            modifier = Modifier.size(12.dp),
        )
        Spacer(Modifier.width(4.dp))
        Column {
            Label(name, 9.5f, V2Colors.ink(.72f), maxLines = 1, modifier = Modifier.widthIn(max = 140.dp))
            Label(formatFileSize(size), 8f, V2Colors.ink(.34f), mono = true)
        }
        if (onRemove != null) {
            Spacer(Modifier.width(4.dp))
            Icon(
                Icons.Outlined.Close,
                contentDescription = "移除附件",
                tint = V2Colors.ink(.38f),
                modifier = Modifier
                    .size(14.dp)
                    .clip(CircleShape)
                    .clickable(onClick = onRemove),
            )
        }
    }
}

@Composable
private fun UploadingAttachmentChip() {
    Row(
        Modifier
            .clip(RoundedCornerShape(10.dp))
            .background(V2Colors.amber500.copy(alpha = .08f))
            .border(1.dp, V2Colors.amber500.copy(alpha = .20f), RoundedCornerShape(10.dp))
            .padding(horizontal = 8.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        CircularProgressIndicator(
            modifier = Modifier.size(10.dp),
            strokeWidth = 1.5.dp,
            color = V2Colors.amber700,
        )
        Spacer(Modifier.width(5.dp))
        Label("上传中…", 9.5f, V2Colors.amber700, mono = true)
    }
}

/** 非逐字流式 Agent 的标注：能力可用，只是正文不会逐 token 到达。 */
@Composable
internal fun NonStreamingBadge() {
    Box(
        Modifier
            .clip(RoundedCornerShape(999.dp))
            .background(V2Colors.amber500.copy(alpha = .14f))
            .border(1.dp, V2Colors.amber500.copy(alpha = .32f), RoundedCornerShape(999.dp))
            .padding(horizontal = 5.dp, vertical = 1.dp),
    ) {
        Label("非逐字流式", 8f, V2Colors.amber700, maxLines = 1)
    }
}

/** 文件大小：给用户看的一行短标签。 */
internal fun formatFileSize(bytes: Long): String = when {
    bytes < 0 -> "大小未知"
    bytes < 1024 -> "$bytes B"
    bytes < 1024 * 1024 -> String.format(Locale.US, "%.1f KB", bytes / 1024.0)
    else -> String.format(Locale.US, "%.1f MB", bytes / (1024.0 * 1024.0))
}
