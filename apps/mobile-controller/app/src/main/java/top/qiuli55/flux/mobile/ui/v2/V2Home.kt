package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButtonVariant
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxIconButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxIconButtonVariant
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxNewChatFab
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxTextButton
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxAssistantEntryCard
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxEmptyIllustration
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxEmptyIllustrationVariant
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxNote
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxRecentChatRow
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxRecentChatState
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxChipTone
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxDeviceFilterChip
import top.qiuli55.flux.mobile.core.designsystem.component.feedback.FluxSkeletonBlock
import top.qiuli55.flux.mobile.core.designsystem.component.header.FluxRootHeader
import top.qiuli55.flux.mobile.core.designsystem.component.input.FluxSearchField
import top.qiuli55.flux.mobile.core.designsystem.component.list.FluxSectionHeader
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

/** 纸间对话首页，助理空间独立于普通单聊。 */
@Composable
@OptIn(ExperimentalLayoutApi::class)
fun V2HomeScreen(
    device: String,
    connectedDevice: String,
    onDeviceChange: (String) -> Unit,
    conversations: List<V2Conversation>,
    loading: Boolean,
    error: String?,
    extraTop: Dp,
    onOpenAssistant: () -> Unit,
    onOpenConversation: (V2Conversation) -> Unit,
    onDeleteConversation: (V2Conversation) -> Unit,
    onNewChat: () -> Unit,
    onRefresh: () -> Unit,
    onRetryConversations: () -> Unit = onRefresh,
    nextStep: FirstChatStep? = null,
    onRetryAgents: () -> Unit = onRefresh,
) {
    var searchOpen by rememberSaveable { mutableStateOf(false) }
    var query by rememberSaveable { mutableStateOf("") }
    var menuOpen by remember { mutableStateOf(false) }
    var openRow by remember { mutableStateOf<String?>(null) }
    var swipeDirection by remember { mutableStateOf(-1) }
    val colors = FluxTheme.colors
    val context = LocalContext.current
    // 只存本机的关闭偏好。无需读取账号、模型目录或申请模型授权。
    val prefs = remember(context) { context.getSharedPreferences("flux_first_chat", 0) }
    var dismissed by remember(prefs) { mutableStateOf(prefs.getBoolean("dismissed", false)) }
    val inbox = LocalDraftInbox.current
    val incoming = inbox?.pending
    val listState = rememberLazyListState()
    LaunchedEffect(incoming) {
        if (incoming != null) listState.scrollToItem(0)
    }
    val hint = nextStep?.takeIf {
        incoming == null && !dismissed && !searchOpen && device == ALL_DEVICES && !loading && error == null && conversations.isEmpty()
    }
    val devices = remember(conversations, connectedDevice) {
        (listOf(ALL_DEVICES, connectedDevice) + conversations.map { it.device })
            .filter { it.isNotBlank() }.distinct()
    }
    LaunchedEffect(devices, device) {
        if (device !in devices) onDeviceChange(ALL_DEVICES)
    }
    val matches = remember(conversations, device, query) {
        filterPaperConversations(conversations, device, query)
    }
    var selection by remember(device, searchOpen, incoming) { mutableStateOf<ConversationFilter?>(null) }
    val counts = remember(matches) { matches.mapNotNull { it.activityFilter }.groupingBy { it }.eachCount() }
    val selected = selection?.takeIf { it in counts }
    // Revert to the normal list as soon as the last task in the selected group finishes.
    LaunchedEffect(selection, selected) {
        if (selected == null) selection = null
    }
    val visible = remember(matches, selected) {
        if (selected == null) matches else matches.filter { it.activityFilter == selected }
    }
    val toggleSearch = {
        searchOpen = !searchOpen
        if (!searchOpen) query = ""
    }

    // Short windows and enlarged text need a separate action row. Reserving it in a
    // Column keeps the last visible status and the swipe-to-delete target unobstructed.
    val showNewChat = !searchOpen && hint == null && incoming == null
    ConversationWindow(extraTop) { compact ->
        V2PullRefresh(
            modifier = Modifier.fillMaxWidth().weight(1f),
            onRefresh = {
                onRefresh()
                delay(500)
            },
        ) {
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = if (!compact && showNewChat) 102.dp else 12.dp),
            ) {
                item {
                    FluxRootHeader(
                        title = "对话",
                        compact = compact,
                        subtitle = if (conversations.isEmpty()) "先聊聊，或让助理帮你梳理。" else "每个想法，都有下文。",
                        actionIcon = if (searchOpen) FluxIcons.close else FluxIcons.search,
                        actionDescription = if (searchOpen) "退出搜索" else "搜索对话",
                        onAction = toggleSearch,
                    )
                }
                if (incoming != null) {
                    item {
                        SharedTextBanner(incoming, onNewChat) { inbox.discard(incoming) }
                    }
                }
                if (searchOpen) {
                    item {
                        FluxSearchField(query, { query = it }, Modifier.padding(horizontal = 20.dp), "搜索对话或执行 Agent")
                    }
                } else {
                    item {
                        FlowRow(
                            modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Box(Modifier.widthIn(max = 204.dp)) {
                                FluxDeviceFilterChip(device, { menuOpen = true }, selected = device != ALL_DEVICES)
                                DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                                    devices.forEach { name ->
                                        DropdownMenuItem(
                                            text = { Text(name, style = FluxTheme.type.body, color = colors.ink) },
                                            onClick = { onDeviceChange(name); menuOpen = false },
                                        )
                                    }
                                }
                            }
                            if (counts.isNotEmpty()) {
                                FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                    for (filter in ConversationFilter.entries) {
                                        val count = counts[filter] ?: continue
                                        ConversationFilterChip(filter, count, selected == filter) {
                                            openRow = null
                                            selection = if (selected == filter) null else filter
                                        }
                                    }
                                }
                            }
                        }
                    }
                    if (selected == null && incoming == null) {
                        item {
                            FluxAssistantEntryCard(
                                title = "助理",
                                subtitle = if (compact) "汇总所有对话的进度" else "读取全部对话，汇总项目进度",
                                description = "打开独立的助理空间",
                                compact = compact,
                                onClick = onOpenAssistant,
                                modifier = Modifier.padding(horizontal = 20.dp)
                                    .padding(top = 12.dp, bottom = if (compact) 12.dp else 20.dp),
                            )
                        }
                    } else {
                        item { Spacer(Modifier.height(16.dp)) }
                    }
                    item {
                        Spacer(Modifier.fillMaxWidth().padding(horizontal = 20.dp).height(1.dp).background(colors.line))
                        FluxSectionHeader(
                            selected?.label ?: "最近",
                            Modifier.padding(vertical = 16.dp),
                            note = when {
                                error != null && conversations.isNotEmpty() -> "上次同步"
                                selected != null -> "再点一次查看全部"
                                else -> "普通一对一对话"
                            },
                        )
                    }
                }
                if (error != null) {
                    item {
                        Column(Modifier.padding(horizontal = 20.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                            FluxNote(FluxChipTone.Error, if (conversations.isEmpty()) "对话列表没有加载出来" else "刷新失败，显示上次同步结果", error)
                            FluxButton("重新加载", onRetryConversations, Modifier.fillMaxWidth(), variant = FluxButtonVariant.Secondary, enabled = !loading)
                        }
                    }
                }
                if (loading && visible.isEmpty()) {
                    items(3) {
                        Row(
                            Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 15.dp),
                            horizontalArrangement = Arrangement.spacedBy(14.dp),
                        ) {
                            Box(Modifier.size(39.dp).background(colors.subtle, FluxTheme.shapes.r12))
                            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                FluxSkeletonBlock(.55f, height = 12.dp)
                                FluxSkeletonBlock(.75f)
                            }
                        }
                    }
                } else if (visible.isEmpty() && error == null) {
                    item {
                        if (searchOpen || device != ALL_DEVICES) {
                            Text(
                                "没有找到相关对话",
                                Modifier.fillMaxWidth().padding(32.dp),
                                style = FluxTheme.type.body,
                                color = colors.secondary,
                                textAlign = TextAlign.Center,
                            )
                        } else {
                            Column(
                                Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 24.dp),
                                verticalArrangement = Arrangement.spacedBy(14.dp),
                                horizontalAlignment = Alignment.CenterHorizontally,
                            ) {
                                FluxEmptyIllustration(FluxEmptyIllustrationVariant.Icon, icon = FluxIcons.chat)
                                if (hint == null) {
                                    Text("暂无对话", style = FluxTheme.type.body, color = colors.secondary)
                                } else {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(hint.message, style = FluxTheme.type.body, color = colors.ink, modifier = Modifier.weight(1f, fill = false))
                                        FluxIconButton(
                                            icon = FluxIcons.close,
                                            contentDescription = "关闭新手提示",
                                            variant = FluxIconButtonVariant.Bare,
                                            onClick = {
                                                dismissed = true
                                                prefs.edit().putBoolean("dismissed", true).apply()
                                            },
                                        )
                                    }
                                    FluxTextButton(hint.action, if (hint == FirstChatStep.Start) onNewChat else onRetryAgents)
                                }
                            }
                        }
                    }
                } else {
                    items(visible, key = { it.id }) { conversation ->
                        val agent = V2Registry.agents.firstOrNull { it.id == conversation.agentId }?.name
                            ?: if (conversation.agentId.isBlank()) "Flux" else "对话"
                        val remove = {
                            openRow = null
                            onDeleteConversation(conversation)
                        }
                        V2SwipeRow(
                            open = openRow == conversation.id,
                            openDir = swipeDirection,
                            onOpenChange = { open, direction ->
                                if (open) {
                                    openRow = conversation.id
                                    swipeDirection = direction
                                } else if (openRow == conversation.id) {
                                    openRow = null
                                }
                            },
                            rightAction = {
                                FluxTextButton("删除对话", remove, danger = true)
                            },
                        ) {
                            val badge = conversation.activityBadge(stale = error != null)
                            FluxRecentChatRow(
                                agentInitial = agent.take(1).uppercase(),
                                title = conversation.title,
                                subtitle = if (badge == FluxRecentChatState.None) {
                                    "$agent · ${conversation.displayStatus(error != null)}"
                                } else {
                                    listOf(agent, conversation.device).filter(String::isNotBlank).distinct().joinToString(" · ")
                                },
                                time = conversation.updated,
                                state = badge,
                                onClick = {
                                    if (openRow == conversation.id) openRow = null else onOpenConversation(conversation)
                                },
                                modifier = Modifier.semantics {
                                    customActions = listOf(CustomAccessibilityAction("删除对话") { remove(); true })
                                },
                            )
                        }
                    }
                }
            }
            if (showNewChat && !compact) {
                FluxNewChatFab(onNewChat, Modifier.align(Alignment.BottomEnd).padding(end = 20.dp, bottom = 18.dp))
            }
        }
        if (showNewChat && compact) {
            FluxButton(
                text = "新建对话",
                onClick = onNewChat,
                icon = FluxIcons.plus,
                modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp),
            )
        }
    }
}

// Use this pane's height after system bars, navigation and split-screen resizing.
@Composable
private fun ConversationWindow(extraTop: Dp, content: @Composable ColumnScope.(Boolean) -> Unit) {
    BoxWithConstraints(Modifier.fillMaxSize().padding(top = extraTop)) {
        val compact = maxHeight < 700.dp || LocalDensity.current.fontScale >= 1.25f
        Column(Modifier.fillMaxSize()) { content(compact) }
    }
}

internal fun filterPaperConversations(
    conversations: List<V2Conversation>,
    device: String,
    query: String,
): List<V2Conversation> {
    val needle = query.trim()
    return conversations.filter { conversation ->
        (device == ALL_DEVICES || conversation.device == device) &&
            (needle.isEmpty() ||
                conversation.title.contains(needle, ignoreCase = true) ||
                conversation.device.contains(needle, ignoreCase = true) ||
                demoAgent(conversation.agentId).name.contains(needle, ignoreCase = true))
    }
}

internal enum class ConversationFilter(val label: String) {
    DECISION("待确认"), ACTIVE("进行中"),
}

internal val V2Conversation.activityFilter: ConversationFilter?
    get() = when {
        status?.isFinished == true -> null
        needsDecision -> ConversationFilter.DECISION
        status == V2TaskStatus.RUNNING -> ConversationFilter.ACTIVE
        else -> null
    }

internal fun V2Conversation.activityBadge(stale: Boolean): FluxRecentChatState = when {
    stale -> FluxRecentChatState.None
    activityFilter == ConversationFilter.DECISION -> FluxRecentChatState.AwaitingDecision
    activityFilter == ConversationFilter.ACTIVE -> FluxRecentChatState.Running
    status == V2TaskStatus.FAILED -> FluxRecentChatState.Failed
    else -> FluxRecentChatState.None
}

internal fun V2Conversation.displayStatus(stale: Boolean): String {
    val label = when (activityFilter) {
        ConversationFilter.DECISION -> "待确认"
        ConversationFilter.ACTIVE -> status?.label
        else -> statusNote ?: status?.label
    } ?: device
    return if (stale) "上次同步 · $label" else label
}

@Composable
private fun ConversationFilterChip(
    filter: ConversationFilter,
    count: Int,
    selected: Boolean,
    onToggle: () -> Unit,
) {
    Box(
        Modifier.heightIn(min = 48.dp)
            .toggleable(value = selected, role = Role.Checkbox, onValueChange = { onToggle() }),
        contentAlignment = Alignment.Center,
    ) {
        val active = selected || filter == ConversationFilter.DECISION
        Label(
            text = "${filter.label} $count",
            size = 12f,
            color = when {
                selected -> V2Colors.actionInk
                active -> V2Colors.accent
                else -> V2Colors.ink(.76f)
            },
            weight = FontWeight.Medium,
            modifier = Modifier
                .background(
                    when {
                        selected -> V2Colors.cyan400
                        active -> V2Colors.accentBg
                        else -> V2Colors.ink(.06f)
                    },
                    RoundedCornerShape(10.dp),
                )
                .padding(horizontal = 10.dp, vertical = 6.dp),
        )
    }
}
