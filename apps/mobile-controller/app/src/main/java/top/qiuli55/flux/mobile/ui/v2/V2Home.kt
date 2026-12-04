package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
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
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButtonVariant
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
) {
    var searchOpen by rememberSaveable { mutableStateOf(false) }
    var query by rememberSaveable { mutableStateOf("") }
    var menuOpen by remember { mutableStateOf(false) }
    var openRow by remember { mutableStateOf<String?>(null) }
    var swipeDirection by remember { mutableStateOf(-1) }
    val colors = FluxTheme.colors
    val devices = remember(conversations, connectedDevice) {
        (listOf(ALL_DEVICES, connectedDevice) + conversations.map { it.device })
            .filter { it.isNotBlank() }.distinct()
    }
    LaunchedEffect(devices, device) {
        if (device !in devices) onDeviceChange(ALL_DEVICES)
    }
    val visible = remember(conversations, device, query) {
        filterPaperConversations(conversations, device, query)
    }
    val toggleSearch = {
        searchOpen = !searchOpen
        if (!searchOpen) query = ""
    }

    Box(Modifier.fillMaxSize().padding(top = extraTop)) {
        V2PullRefresh(
            modifier = Modifier.fillMaxSize(),
            onRefresh = {
                onRefresh()
                delay(500)
            },
        ) {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 102.dp),
            ) {
                item {
                    FluxRootHeader(
                        title = "对话",
                        subtitle = if (conversations.isEmpty()) "先聊聊，或让助理帮你梳理。" else "每个想法，都有下文。",
                        actionIcon = if (searchOpen) FluxIcons.close else FluxIcons.search,
                        actionDescription = if (searchOpen) "退出搜索" else "搜索对话",
                        onAction = toggleSearch,
                    )
                }
                if (searchOpen) {
                    item {
                        FluxSearchField(query, { query = it }, Modifier.padding(horizontal = 20.dp), "搜索对话或执行 Agent")
                    }
                } else {
                    item {
                        Row(
                            Modifier.fillMaxWidth().padding(horizontal = 20.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Box {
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
                            if (conversations.isNotEmpty()) FluxTextButton("搜索对话", toggleSearch)
                        }
                    }
                    item {
                        FluxAssistantEntryCard(
                            title = "助理",
                            subtitle = "读取全部对话，汇总项目进度",
                            description = "打开独立的助理空间",
                            onClick = onOpenAssistant,
                            modifier = Modifier.padding(horizontal = 20.dp).padding(top = 12.dp, bottom = 20.dp),
                        )
                    }
                    item {
                        Spacer(Modifier.fillMaxWidth().padding(horizontal = 20.dp).height(1.dp).background(colors.line))
                        FluxSectionHeader("最近", Modifier.padding(vertical = 16.dp), note = "普通一对一对话")
                    }
                }
                if (error != null) {
                    item {
                        Column(Modifier.padding(horizontal = 20.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                            FluxNote(FluxChipTone.Error, "对话列表没有加载出来", error)
                            FluxButton("重新加载", onRefresh, Modifier.fillMaxWidth(), variant = FluxButtonVariant.Secondary, enabled = !loading)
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
                                Text("还没有普通单聊", style = FluxTheme.type.serifHeadline, color = colors.ink)
                                Text("在右下角新建，选择执行 Agent 后开始。", style = FluxTheme.type.caption, color = colors.secondary)
                            }
                        }
                    }
                } else {
                    items(visible, key = { it.id }) { conversation ->
                        val agent = demoAgent(conversation.agentId).name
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
                            FluxRecentChatRow(
                                agentInitial = agent.take(1).uppercase(),
                                title = conversation.title,
                                subtitle = listOfNotNull(agent, conversation.statusNote ?: conversation.status?.label ?: conversation.device)
                                    .joinToString(" · "),
                                time = conversation.updated,
                                state = when (conversation.status) {
                                    V2TaskStatus.RUNNING -> FluxRecentChatState.Running
                                    V2TaskStatus.FAILED -> FluxRecentChatState.Failed
                                    else -> FluxRecentChatState.None
                                },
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
        }
        if (!searchOpen) {
            FluxNewChatFab(onNewChat, Modifier.align(Alignment.BottomEnd).padding(end = 20.dp, bottom = 18.dp))
        }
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
