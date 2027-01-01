package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.sp
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Popup
import androidx.compose.ui.window.PopupPositionProvider
import androidx.compose.ui.window.PopupProperties

/**
 * 输入栏的两个小窗：Agent 胶囊 / 模型立方体。
 *
 * 两者共用同一套 Flux 卡片语言（圆角、描边、阴影、行尾勾选），只锚定在各自按钮上，
 * 不再使用 Material3 默认 DropdownMenu 的等宽菜单壳，也不做成半屏底栏。
 */

// ------------------------------------------------------------------ 副行文案（纯函数）

/**
 * Agent 小窗副行：该 Agent 实际会用的可读模型名；没有可用模型时返回 null（副行不渲染）。
 *
 * 真实切换口径（backend/task_engine/repository.py）：
 *  - `set_agent` / `apply_pending_agent` 都会清掉任务级 `model` / `api_key_id`，
 *    所以切到另一个 Agent 后用的是该 Agent 的第一个可用模型；
 *  - 排队中的目标（pendingAgentId）在本轮结束后走同一条路径，副行要显示即将生效的模型；
 *  - 当前 Agent 则跟着正在用的模型走（按 model + keyId 匹配可读 label）。
 */
internal fun agentMenuModelLabel(
    option: V2AgentOption,
    currentAgentId: String,
    currentModel: String,
    currentModelKeyId: String?,
    pendingAgentId: String?,
): String? {
    val models = option.models
    // 没有可用模型：不给空行，也不拿 role / 内部 id 凑数。
    if (option.agent.id == pendingAgentId) {
        return models.nativeDefault()?.label?.takeIf { it.isNotBlank() }
    }
    if (option.agent.id == currentAgentId) {
        if (currentModelKeyId == "flux:newapi" && currentModel.isNotBlank()) return "$currentModel · Flux 内置模型"
        val inUse = models.firstOrNull { it.model == currentModel && it.keyId == currentModelKeyId }
        return (inUse?.label ?: currentModel).takeIf { it.isNotBlank() }
            ?: models.nativeDefault()?.label?.takeIf { it.isNotBlank() }
    }
    return models.nativeDefault()?.label?.takeIf { it.isNotBlank() }
}

/**
 * 模型小窗副行：只写真实状态。
 *
 * 模型切换是立即写入任务、下一条 Run 生效，没有「本轮结束后切换」的排队，
 * 因此这里只说「当前在用」和「密钥库」，不编造生效时机。
 */
internal fun modelMenuSubtitle(
    option: V2ModelOption,
    currentModel: String,
    currentModelKeyId: String?,
): String? {
    val inUse = option.model == currentModel && option.keyId == currentModelKeyId
    return when {
        inUse && option.keyId != null -> "当前在用 · 密钥库"
        inUse -> "当前在用"
        option.keyId != null -> "密钥库"
        else -> null
    }
}

// ------------------------------------------------------------------ 定位

/**
 * 贴着锚点（Agent 胶囊 / 模型立方体）定位的小窗：
 * 优先在锚点上方展开；上方空间不足时落到下方，最后兜底夹在窗口内。
 *
 * [insetPx] 是 Popup 内容给投影预留的内边距：窗口只有和内容一样大时，卡片外侧的
 * 阴影才不会被窗口裁掉，因此定位按「卡片本身」计算，再整体减去这圈留白。
 */
private class AnchoredMenuPositionProvider(
    private val alignToAnchorEnd: Boolean,
    private val gapPx: Int,
    private val marginPx: Int,
    private val insetPx: Int,
) : PopupPositionProvider {
    override fun calculatePosition(
        anchorBounds: IntRect,
        windowSize: IntSize,
        layoutDirection: LayoutDirection,
        popupContentSize: IntSize,
    ): IntOffset {
        val cardWidth = (popupContentSize.width - insetPx * 2).coerceAtLeast(0)
        val cardHeight = (popupContentSize.height - insetPx * 2).coerceAtLeast(0)

        val maxX = (windowSize.width - cardWidth - marginPx).coerceAtLeast(marginPx)
        val rawX = if (alignToAnchorEnd) {
            anchorBounds.right - cardWidth
        } else {
            anchorBounds.left
        }
        val x = rawX.coerceIn(marginPx, maxX)

        val maxY = (windowSize.height - cardHeight - marginPx).coerceAtLeast(marginPx)
        val above = anchorBounds.top - cardHeight - gapPx
        val below = anchorBounds.bottom + gapPx
        val y = when {
            above >= marginPx -> above
            below <= maxY -> below
            else -> maxY
        }
        return IntOffset(x - insetPx, y - insetPx)
    }
}

// ------------------------------------------------------------------ 共用卡片 / 行

/** 两个小窗共用的卡片壳：深色浅色同一套圆角、描边与阴影。 */
@Composable
internal fun FluxPickerMenu(
    expanded: Boolean,
    onDismissRequest: () -> Unit,
    width: Dp,
    testTag: String,
    alignToAnchorEnd: Boolean = false,
    maxHeight: Dp = 360.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    if (!expanded) return
    val density = LocalDensity.current
    val gapPx = with(density) { 10.dp.roundToPx() }
    val marginPx = with(density) { 12.dp.roundToPx() }
    val shadowInset = 14.dp
    val insetPx = with(density) { shadowInset.roundToPx() }
    val positionProvider = remember(alignToAnchorEnd, gapPx, marginPx, insetPx) {
        AnchoredMenuPositionProvider(alignToAnchorEnd, gapPx, marginPx, insetPx)
    }
    Popup(
        popupPositionProvider = positionProvider,
        onDismissRequest = onDismissRequest,
        properties = PopupProperties(focusable = true),
    ) {
        Box {
            // 投影留白里点一下也关窗：这一圈属于 Popup 窗口，不接管就会变成死区。
            Box(
                Modifier
                    .matchParentSize()
                    .pointerInput(Unit) {
                        detectTapGestures { onDismissRequest() }
                    },
            )
            Surface(
                modifier = Modifier
                    .padding(shadowInset)
                    .width(width)
                    .testTag(testTag),
                shape = RoundedCornerShape(20.dp),
                color = V2Colors.surface,
                contentColor = V2Colors.ink,
                tonalElevation = 0.dp,
                shadowElevation = 16.dp,
                border = BorderStroke(1.dp, V2Colors.line),
            ) {
                Column(
                    modifier = Modifier
                        .heightIn(max = maxHeight)
                        .padding(6.dp)
                        .verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(2.dp),
                    content = content,
                )
            }
        }
    }
}

/**
 * 小窗里的一行：整行可点，选中行用底色 + 描边强调，勾选固定在行尾。
 * 最小高度 46dp，保证触摸目标不小于 44dp。
 */
@Composable
internal fun FluxPickerRow(    selected: Boolean,
    testTag: String,
    onClick: () -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) {
    val shape = RoundedCornerShape(14.dp)
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 46.dp)
            .testTag(testTag)
            .clip(shape)
            .background(if (selected) V2Colors.ink(.06f) else Color.Transparent)
            .then(
                if (selected) {
                    Modifier.border(1.dp, V2Colors.ink(.12f), shape)
                } else {
                    Modifier
                },
            )
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f), content = content)
        Spacer(Modifier.width(6.dp))
        // 勾选固定占位：有选中时不会把名字挤走，也不会挤在名字后面。
        Box(Modifier.size(18.dp), contentAlignment = Alignment.Center) {
            if (selected) {
                Icon(
                    Icons.Outlined.Check,
                    contentDescription = "使用中",
                    tint = V2Colors.ink(.85f),
                    modifier = Modifier.size(17.dp),
                )
            }
        }
    }
}

/**
 * 操作菜单里的一行：图标 + 文字，可带行尾状态（如「已开启」）。
 * 按下有底色反馈；危险操作（删除等）用玫红，不与普通操作混在一起。
 */
@Composable
internal fun FluxMenuRow(
    icon: ImageVector,
    label: String,
    modifier: Modifier = Modifier,
    danger: Boolean = false,
    enabled: Boolean = true,
    trailing: (@Composable () -> Unit)? = null,
    testTag: String = "",
    onClick: () -> Unit,
)
{
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val shape = RoundedCornerShape(14.dp)
    val tint = if (danger) V2Colors.rose else V2Colors.ink(.62f)
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 46.dp)
            .testTag(testTag)
            .clip(shape)
            .background(if (pressed) V2Colors.ink(.06f) else Color.Transparent)
            .clickable(interactionSource = interaction, indication = null, enabled = enabled, onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(10.dp))
        Label(
            label,
            13f,
            if (danger) V2Colors.rose else V2Colors.ink(.88f),
            FontWeight.Medium,
            modifier = Modifier.weight(1f),
            maxLines = 1,
        )
        if (trailing != null) {
            Spacer(Modifier.width(8.dp))
            trailing()
        }
    }
}

// ------------------------------------------------------------------ Agent 小窗

/** Agent 胶囊点开的小窗：官方运行时图标 + 名称 + 会实际使用的模型副行。 */
@Composable
internal fun FluxAgentMenu(
    expanded: Boolean,
    onDismissRequest: () -> Unit,
    options: List<V2AgentOption>,
    currentAgentId: String,
    currentModel: String,
    currentModelKeyId: String?,
    pendingAgentId: String?,
    onPick: (String) -> Unit,
) {
    FluxPickerMenu(
        expanded = expanded,
        onDismissRequest = onDismissRequest,
        width = 272.dp,
        testTag = V2ComposerTags.AGENT_MENU,
        alignToAnchorEnd = false,
    ) {
        options.forEach { option ->
            val agent = option.agent
            val selected = agent.id == currentAgentId
            val pending = agent.id == pendingAgentId
            val subtitle = agentMenuModelLabel(
                option = option,
                currentAgentId = currentAgentId,
                currentModel = currentModel,
                currentModelKeyId = currentModelKeyId,
                pendingAgentId = pendingAgentId,
            )
            FluxPickerRow(
                selected = selected,
                testTag = V2ComposerTags.AGENT_MENU_ROW_PREFIX + agent.id,
                onClick = {
                    onDismissRequest()
                    onPick(agent.id)
                },
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    AgentRuntimeIcon(agent.runtime, size = 20.dp)
                    Spacer(Modifier.width(9.dp))
                    Column(Modifier.weight(1f)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Label(
                                agent.name,
                                13f,
                                V2Colors.ink(.92f),
                                FontWeight.Medium,
                                modifier = Modifier.weight(1f, fill = false),
                                maxLines = 1,
                            )
                            if (!agent.nativeStreaming) {
                                Spacer(Modifier.width(6.dp))
                                NonStreamingBadge()
                            }
                        }
                        if (subtitle != null) {
                            Spacer(Modifier.height(2.dp))
                            Label(subtitle, 10.5f, V2Colors.ink(.44f), maxLines = 1)
                        }
                        if (pending) {
                            Spacer(Modifier.height(3.dp))
                            Label("本轮结束后切换", 9.5f, V2Colors.amber700, mono = true)
                        }
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ 模型选择

internal fun availableModelChoices(options: List<V2ModelOption>): List<V2ModelOption> =
    visibleBuiltinChoices(options.filter { it.model.isNotBlank() }).distinctBy { it.keyId.orEmpty() to it.model }

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun FluxModelMenu(
    onDismissRequest: () -> Unit,
    options: List<V2ModelOption>,
    currentModel: String,
    currentModelKeyId: String?,
    onRefresh: (() -> Unit)? = null,
    onPick: (V2ModelOption) -> Unit,
) {
    var query by remember { mutableStateOf("") }
    var source by remember { mutableStateOf<String?>(null) }
    var selectionSent by remember { mutableStateOf(false) }
    val focusManager = LocalFocusManager.current
    val keyboardVisible = WindowInsets.ime.getBottom(LocalDensity.current) > 0
    val sources = remember(options) { options.distinctBy { it.keyId.orEmpty() } }
    LaunchedEffect(sources, source) {
        if (source != null && sources.none { it.keyId.orEmpty() == source }) source = null
    }
    val visible = remember(options, source, query, currentModelKeyId, currentModel) {
        val term = query.trim()
        options.filter { option ->
            (source == null || option.keyId.orEmpty() == source) &&
                listOf(option.model, option.label, option.sourceLabel, option.sourceKind)
                    .any { it.contains(term, ignoreCase = true) }
        }.sortedByDescending { it.keyId.orEmpty() == currentModelKeyId.orEmpty() && it.model == currentModel }
    }
    SheetFrame(onDismiss = onDismissRequest, maxHeightFraction = if (keyboardVisible) .96f else .78f) {
        Column(Modifier.fillMaxWidth().testTag(V2ComposerTags.MODEL_MENU).padding(horizontal = 20.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Label("切换模型", 21f, V2Colors.ink, FontWeight.SemiBold, modifier = Modifier.weight(1f))
                if (onRefresh != null) Label("刷新内置模型", 13f, V2Colors.accent,
                    modifier = Modifier.clickable(onClick = onRefresh).padding(vertical = 8.dp))
            }
            Spacer(Modifier.height(13.dp))
            val shape = RoundedCornerShape(12.dp)
            BasicTextField(
                value = query,
                onValueChange = { query = it },
                singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { focusManager.clearFocus() }),
                modifier = Modifier.fillMaxWidth().clip(shape)
                    .background(V2Colors.bg).border(1.dp, V2Colors.line, shape)
                    .testTag(V2ComposerTags.MODEL_SEARCH),
                textStyle = TextStyle(color = V2Colors.ink, fontSize = 15.sp),
                cursorBrush = SolidColor(V2Colors.accent),
                decorationBox = { field ->
                    Row(
                        Modifier.padding(horizontal = 12.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Outlined.Search, contentDescription = "搜索", tint = V2Colors.ink(.60f),
                            modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(8.dp))
                        Box(Modifier.weight(1f)) {
                            if (query.isEmpty()) Label("搜索模型或来源", 14f, V2Colors.ink(.53f), maxLines = 1)
                            field()
                        }
                    }
                },
            )
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 11.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                ModelSourceChip("全部", source == null) { source = null }
                sources.forEach {
                    val id = it.keyId.orEmpty()
                    ModelSourceChip(it.sourceLabel, source == id) { source = id }
                }
            }
        }
        LazyColumn(Modifier.fillMaxWidth().weight(1f).padding(horizontal = 16.dp)) {
            if (visible.isEmpty()) {
                item { Label("没有符合条件的模型", 14f, V2Colors.ink(.55f), modifier = Modifier.padding(14.dp)) }
            }
            items(visible.distinctBy { it.keyId.orEmpty() to it.model }, key = { "${it.keyId.orEmpty()}|${it.model}" }) { option ->
                val selected = option.model == currentModel && option.keyId.orEmpty() == currentModelKeyId.orEmpty()
                FluxPickerRow(
                    selected = selected,
                    testTag = V2ComposerTags.MODEL_MENU_ROW_PREFIX + option.model + "|" + (option.keyId ?: "native"),
                    onClick = {
                        if (option.keyId == "flux:builtin") {
                            onPick(option)
                        } else if (!selectionSent) {
                            selectionSent = true
                            onDismissRequest()
                            if (!selected) onPick(option)
                        }
                    },
                ) {
                    val title = option.label.removeSuffix(" · ${option.sourceLabel}")
                    Label(title, 15f, V2Colors.ink(.91f), FontWeight.Medium, maxLines = 2)
                    Spacer(Modifier.height(3.dp))
                    val subtitle = listOf(
                        option.sourceLabel, option.sourceKind, if (selected) "当前在用" else "",
                    ).filter(String::isNotBlank)
                        .joinToString(" · ")
                    Label(subtitle, 12f, V2Colors.ink(.60f), maxLines = 2)
                }
            }
        }
    }
}

@Composable
internal fun ModelSourceChip(label: String, selected: Boolean, onClick: () -> Unit) {
    Label(
        label, 12f, if (selected) V2Colors.accent else V2Colors.ink(.68f),
        FontWeight.Medium,
        modifier = Modifier.widthIn(max = 210.dp).clip(RoundedCornerShape(16.dp))
            .background(if (selected) V2Colors.accentBg else V2Colors.bg)
            .clickable(onClick = onClick).padding(horizontal = 12.dp, vertical = 8.dp),
        maxLines = 1,
    )
}
