package top.qiuli55.flux.mobile.core.designsystem.gallery

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.component.button.*
import top.qiuli55.flux.mobile.core.designsystem.component.card.*
import top.qiuli55.flux.mobile.core.designsystem.component.chip.*
import top.qiuli55.flux.mobile.core.designsystem.component.common.FluxInteractionPreview
import top.qiuli55.flux.mobile.core.designsystem.component.common.LocalFluxInteractionPreview
import top.qiuli55.flux.mobile.core.designsystem.component.composer.*
import top.qiuli55.flux.mobile.core.designsystem.component.feedback.ComputerOfflineNotice
import top.qiuli55.flux.mobile.core.designsystem.component.feedback.FluxSkeletonBlock
import top.qiuli55.flux.mobile.core.designsystem.component.feedback.FluxSkeletonMessageLines
import top.qiuli55.flux.mobile.core.designsystem.component.header.*
import top.qiuli55.flux.mobile.core.designsystem.component.input.*
import top.qiuli55.flux.mobile.core.designsystem.component.list.*
import top.qiuli55.flux.mobile.core.designsystem.component.message.*
import top.qiuli55.flux.mobile.core.designsystem.component.nav.FluxBottomNav
import top.qiuli55.flux.mobile.core.designsystem.component.nav.FluxBottomTab
import top.qiuli55.flux.mobile.core.designsystem.component.overlay.*
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode

/**
 * FE-01 组件展示页（debug 源集）。
 *
 * 逐项渲染 01 第 6 节组件的适用状态：默认 / 按下 / 焦点 / 选中 / 禁用 /
 * 加载 / 错误；顶栏切换浅色与深色主题（对应 `规范/03_组件与状态_*.png`）。
 */
@Composable
fun ComponentGalleryScreen() {
    var dark by remember { mutableStateOf(false) }
    FluxTheme(mode = if (dark) ThemeMode.DARK else ThemeMode.LIGHT) {
        Column(modifier = Modifier.fillMaxSize().background(FluxTheme.colors.canvas)) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "组件展示 · ${if (dark) "深色" else "浅色"}",
                    style = FluxTheme.type.titleM,
                    color = FluxTheme.colors.ink,
                    modifier = Modifier.weight(1f),
                )
                FluxTextButton(text = "浅色", onClick = { dark = false })
                FluxTextButton(text = "深色", onClick = { dark = true })
            }
            ComponentGalleryBody()
        }
    }
}

/** 供截图测试直接指定主题渲染。 */
@Composable
fun ComponentGalleryContent(mode: ThemeMode) {
    FluxTheme(mode = mode) {
        Box(modifier = Modifier.fillMaxSize().background(FluxTheme.colors.canvas)) {
            ComponentGalleryBody()
        }
    }
}

@Composable
private fun ComponentGalleryBody() {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = androidx.compose.foundation.layout.PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item { GallerySection("6.1 按钮") { ButtonGallery() } }
        item { GallerySection("6.2 芯片与分段") { ChipGallery() } }
        item { GallerySection("6.3 卡片") { CardGallery() } }
        item { GallerySection("6.4 页头") { HeaderGallery() } }
        item { GallerySection("6.5 底部导航") { BottomNavGallery() } }
        item { GallerySection("6.6 输入控件") { InputGallery() } }
        item { GallerySection("6.7 列表行") { ListGallery() } }
        item { GallerySection("6.8 输入区") { ComposerGallery() } }
        item { GallerySection("6.9 浮层") { OverlayGallery() } }
        item { GallerySection("6.10 消息流与反馈") { MessageGallery() } }
    }
}

@Composable
private fun GallerySection(title: String, content: @Composable () -> Unit) {
    Column(modifier = Modifier.fillMaxWidth()) {
        Text(text = title, style = FluxTheme.type.titleM, color = FluxTheme.colors.ink)
        Spacer(modifier = Modifier.height(8.dp))
        content()
    }
}

@Composable
private fun PreviewTile(
    label: String,
    interaction: FluxInteractionPreview = FluxInteractionPreview.Default,
    content: @Composable () -> Unit,
) {
    Column(modifier = Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
        Text(text = label, style = FluxTheme.type.micro, color = FluxTheme.colors.muted)
        Spacer(modifier = Modifier.height(3.dp))
        CompositionLocalProvider(LocalFluxInteractionPreview provides interaction) {
            Box(modifier = Modifier.fillMaxWidth()) { content() }
        }
    }
}

@Composable
private fun ButtonGallery() {
    PreviewTile("主按钮 · 默认") { FluxButton("继续", onClick = {}) }
    PreviewTile("主按钮 · 按下", FluxInteractionPreview.Pressed) { FluxButton("继续", onClick = {}) }
    PreviewTile("主按钮 · 焦点", FluxInteractionPreview.Focused) { FluxButton("继续", onClick = {}) }
    PreviewTile("主按钮 · 禁用") { FluxButton("继续", onClick = {}, enabled = false) }
    PreviewTile("主按钮 · 加载（短）") {
        FluxButton("保存", onClick = {}, loading = FluxButtonLoading.Short)
    }
    PreviewTile("主按钮 · 加载（长）") {
        FluxButton("检查密钥", onClick = {}, loading = FluxButtonLoading.Long, loadingText = "检查中，请稍候")
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FluxButton("次按钮", onClick = {}, variant = FluxButtonVariant.Secondary, modifier = Modifier.weight(1f))
        FluxButton("危险", onClick = {}, variant = FluxButtonVariant.Danger, modifier = Modifier.weight(1f))
    }
    Spacer(modifier = Modifier.height(6.dp))
    FluxButton("色调按钮", onClick = {}, variant = FluxButtonVariant.Tonal)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxCompactButton("保存", onClick = {})
        FluxCompactButton("取消", onClick = {}, primary = false)
        FluxTextButton("文字按钮", onClick = {})
        FluxTextButton("危险文字", onClick = {}, danger = true)
        FluxTextButton("禁用文字", onClick = {}, enabled = false)
    }
    Spacer(modifier = Modifier.height(6.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxIconButton(FluxIcons.search, "搜索", onClick = {})
        FluxIconButton(FluxIcons.plus, "添加", onClick = {}, variant = FluxIconButtonVariant.Accent)
        FluxIconButton(FluxIcons.close, "关闭", onClick = {}, variant = FluxIconButtonVariant.Bare)
        FluxIconButton(FluxIcons.search, "搜索", onClick = {}, enabled = false)
        FluxNewChatFab(onClick = {})
    }
    Spacer(modifier = Modifier.height(6.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxAssistantSwitchButton(onClick = {}, currentAssistant = "主助理")
        FluxAssistantSwitchButton(onClick = {}, expanded = true, currentAssistant = "项目助理 · 星尘")
        FluxAssistantSwitchButton(onClick = {}, enabled = false)
    }
    Row(modifier = Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FluxPanelButton("面板按钮", onClick = {}, modifier = Modifier.weight(1f))
        FluxPanelButton("危险面板", onClick = {}, variant = FluxButtonVariant.Danger, modifier = Modifier.weight(1f))
    }
}

@Composable
private fun ChipGallery() {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxStatusChip("中性")
        FluxStatusChip("进行中", tone = FluxChipTone.Accent)
        FluxStatusChip("已完成", tone = FluxChipTone.Success)
        FluxStatusChip("停止中", tone = FluxChipTone.Warn)
        FluxStatusChip("失败", tone = FluxChipTone.Error)
    }
    Spacer(modifier = Modifier.height(6.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxDeviceFilterChip("全部设备", onClick = {})
        FluxDeviceFilterChip("工作室电脑", onClick = {}, selected = true)
    }
    Spacer(modifier = Modifier.height(6.dp))
    FluxSegmentedFilter(listOf("全部", "文档", "设计稿 / 画布", "交互页面"), selectedIndex = 1, onSelected = {})
    Spacer(modifier = Modifier.height(6.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxEngineChip("执行 Agent", "Claude", onClick = {}, modifier = Modifier.weight(1f))
        FluxEngineChip("模型", "Opus", onClick = {}, expanded = true, modifier = Modifier.weight(1f))
        FluxEngineChip("思考", "高", onClick = {}, modifier = Modifier.weight(1f))
    }
    Row(modifier = Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        FluxEngineChip("模型", "加载中", onClick = {}, loading = true, modifier = Modifier.weight(1f))
        FluxEngineChip("模型", "来源失效", onClick = {}, error = true, modifier = Modifier.weight(1f))
        FluxEngineChip("模型", "未配置", onClick = {}, unconfigured = true, modifier = Modifier.weight(1f))
    }
    Spacer(modifier = Modifier.height(6.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxRequestTag("技能：周报", onRemove = {})
        FluxRequestTag("连接器：GitHub", onRemove = {})
        FluxRequestTag("自动使用：搜索", tone = FluxChipTone.Neutral)
    }
    Spacer(modifier = Modifier.height(6.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxAgentSegment("Claude", selected = true, onClick = {})
        FluxAgentSegment("Codex", selected = false, onClick = {})
        FluxAgentSegment("Cursor", selected = false, onClick = {}, available = false)
    }
    Spacer(modifier = Modifier.height(6.dp))
    FluxThinkingSegment(listOf("关", "低", "中", "高"), selectedIndex = 2, onSelected = {})
}

@Composable
private fun CardGallery() {
    FluxContentCard {
        Text("内容卡 small", style = FluxTheme.type.label, color = FluxTheme.colors.ink)
        Text("16 dp 内边距、1 dp 描边", style = FluxTheme.type.caption, color = FluxTheme.colors.secondary)
    }
    Spacer(modifier = Modifier.height(8.dp))
    FluxContentCard(size = FluxContentCardSize.Large, onClick = {}) {
        Text("内容卡 large（可点击）", style = FluxTheme.type.label, color = FluxTheme.colors.ink)
    }
    Spacer(modifier = Modifier.height(8.dp))
    FluxAssistantEntryCard(
        title = "助理",
        subtitle = "读取全部对话，汇总项目进度",
        description = "主助理 / 项目助理 · 独立的助理空间",
        statusLine = "主助理正在跟进 2 项",
        onClick = {},
    )
    Spacer(modifier = Modifier.height(8.dp))
    FluxRecentChatRow("C", "整理本周进度", "Claude · 已整理 3 个创作", "10:18", onClick = {})
    FluxRecentChatRow("X", "修复登录失败", "Codex · 正在检查密钥", "10:02", onClick = {}, state = FluxRecentChatState.Running)
    FluxRecentChatRow("G", "重构导航", "Cursor · 请求失败", "昨天", onClick = {}, state = FluxRecentChatState.Failed)
    Spacer(modifier = Modifier.height(8.dp))
    FluxAssetCard(FluxAssetType.Doc, "周报草稿", "已整理 · 来自当前对话", onClick = {})
    FluxAssetCard(FluxAssetType.Design, "首页画布", "已整理 · 来自当前对话", onClick = {})
    Spacer(modifier = Modifier.height(8.dp))
    FluxWorkCardDoc("文档", "本周项目进度汇总", "汇总了对话、画布与页面三类创作的最新变化。", "今天 10:18 · 来自对话", onClick = {})
    Spacer(modifier = Modifier.height(8.dp))
    FluxWorkCardThumbnail("设计稿 / 画布", "纸间首页", onClick = {}, thumbnail = { FluxSkeletonBlock(1f) })
    Spacer(modifier = Modifier.height(8.dp))
    FluxSubtaskCard(
        title = "临时子任务 · 汇总进度",
        execution = "执行：Claude · Opus",
        steps = listOf(
            FluxSubtaskStep("读取最近对话", "12 个对话", FluxSubtaskStepStatus.Done),
            FluxSubtaskStep("整理创作", "3 个创作", FluxSubtaskStepStatus.Running),
            FluxSubtaskStep("生成摘要", "", FluxSubtaskStepStatus.Waiting),
        ),
        expanded = false,
        onToggleExpand = {},
    )
    Spacer(modifier = Modifier.height(8.dp))
    FluxSubtaskCard(
        title = "临时子任务 · 汇总进度",
        execution = "执行：Claude · Opus",
        steps = listOf(
            FluxSubtaskStep("读取最近对话", "12 个对话", FluxSubtaskStepStatus.Done),
            FluxSubtaskStep("整理创作", "3 个创作", FluxSubtaskStepStatus.Failed),
        ),
        expanded = true,
        onToggleExpand = {},
        terminal = FluxSubtaskTerminal("失败", FluxChipTone.Error),
    )
    Spacer(modifier = Modifier.height(8.dp))
    FluxLinkedConversationCard(
        tag = "关联对话",
        title = "修复登录失败",
        meta = "Codex · 上次更新 10:02",
        statusText = "进行中",
        statusTone = FluxChipTone.Accent,
        onReadHistory = {},
        onContinue = {},
        onCopy = {},
        continueEnabled = false,
        continueBlockedReason = "当前对话仍在执行",
    )
    Spacer(modifier = Modifier.height(8.dp))
    FluxOptionCard("跟随系统", selected = true, onClick = {}, description = "随系统深浅色切换")
    FluxOptionCard("深色", selected = false, onClick = {}, description = "始终使用暖炭深色")
    FluxOptionCard("轻量编辑", selected = true, onClick = {}, variant = FluxOptionCardVariant.Tile)
    FluxOptionCard("禁用选项", selected = false, onClick = {}, enabled = false, description = "当前不可用")
    Spacer(modifier = Modifier.height(8.dp))
    FluxResultPanel(FluxResultPanelState.Checking, "正在检查密钥", "最长需要 10 秒。")
    Spacer(modifier = Modifier.height(8.dp))
    FluxResultPanel(FluxResultPanelState.Success, "检查通过", "密钥可用。")
    Spacer(modifier = Modifier.height(8.dp))
    FluxResultPanel(FluxResultPanelState.Error, "检查失败", "密钥无效或已过期。", conclusion = "请更新密钥后重试。")
    Spacer(modifier = Modifier.height(8.dp))
    FluxNote(FluxChipTone.Accent, "提示", "只切换下一次请求的模型。")
    FluxNote(FluxChipTone.Success, "已保存", "修改已保存在本机。")
    FluxNote(FluxChipTone.Warn, "需要确认", "该操作会重新执行。")
    FluxNote(FluxChipTone.Error, "保存失败", "当前离线，修改仍保留在本机。")
    Spacer(modifier = Modifier.height(8.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(24.dp)) {
        FluxStateStamp(success = true, title = "已完成", subtitle = "结果已放入创作")
        FluxStateStamp(success = false, title = "失败", subtitle = "请检查连接后重试")
    }
    Spacer(modifier = Modifier.height(8.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(24.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxEmptyIllustration(FluxEmptyIllustrationVariant.Paper, modifier = Modifier.size(152.dp))
        FluxEmptyIllustration(FluxEmptyIllustrationVariant.Icon, modifier = Modifier.size(120.dp), icon = FluxIcons.chat)
    }
}

@Composable
private fun HeaderGallery() {
    FluxRootHeader("对话", "继续最近的对话，或开始新的单聊", FluxIcons.search, {}, "搜索对话")
    Spacer(modifier = Modifier.height(8.dp))
    FluxDetailHeader("设置", subtitle = "外观与账号", onBack = {}, action = {
        FluxIconButton(FluxIcons.settings, "设置", onClick = {})
    })
    Spacer(modifier = Modifier.height(8.dp))
    FluxChatHeader("与 Claude 的对话", "与 Claude 的一对一对话", FluxChatHeaderVariant.Normal, onBack = {}, onMore = {})
    FluxChatHeader("主助理", "助理空间 · 全局总管", FluxChatHeaderVariant.Assistant, trailing = {
        FluxAssistantSwitchButton(onClick = {}, currentAssistant = "主助理")
    })
    FluxChatHeader("项目助理 · 星尘", "助理空间 · 项目进度管家", FluxChatHeaderVariant.Project, trailing = {
        FluxAssistantSwitchButton(onClick = {}, currentAssistant = "项目助理 · 星尘")
    })
    Spacer(modifier = Modifier.height(8.dp))
    FluxAuthHeader("登录 Flux", "使用订阅账号或 API 密钥继续。", "账号登录", onBack = {})
}

@Composable
private fun BottomNavGallery() {
    PreviewTile("选中：对话") { FluxBottomNav(FluxBottomTab.Chat, {}) }
    PreviewTile("选中：创作") { FluxBottomNav(FluxBottomTab.Create, {}) }
    PreviewTile("选中：我的 · 有未读") { FluxBottomNav(FluxBottomTab.Me, {}, hasUnreadOnMe = true) }
}

@Composable
private fun InputGallery() {
    var text by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("secret") }
    var otp by remember { mutableStateOf("12") }
    var toggleOn by remember { mutableStateOf(true) }
    var toggleOff by remember { mutableStateOf(false) }
    var checkbox by remember { mutableStateOf(true) }
    FluxTextField(value = text, onValueChange = { text = it }, label = "对话名称", placeholder = "输入对话名称")
    FluxTextField(value = "已填写", onValueChange = {}, label = "有值")
    FluxTextField(value = "", onValueChange = {}, label = "错误", error = "名称不能为空")
    FluxTextField(value = "禁用", onValueChange = {}, label = "禁用", enabled = false)
    FluxTextField(value = "只读脱敏值", onValueChange = {}, label = "只读", readOnly = true)
    FluxTextField(value = password, onValueChange = { password = it }, label = "密码", isPassword = true)
    FluxSelect("设备", "全部设备", onClick = {})
    FluxSearchField(value = "", onValueChange = {}, placeholder = "搜索对话")
    FluxSearchField(value = "周报", onValueChange = {}, placeholder = "搜索对话")
    FluxAddressBar(url = "flux.example.com/projects", onUrlChange = {}, loading = true)
    FluxOtpBoxes(value = otp, length = 6, onValueChange = { otp = it })
    FluxOtpBoxes(value = "123", length = 6, onValueChange = {}, error = true)
    FluxToggle(checked = toggleOn, onCheckedChange = { toggleOn = it }, title = "允许自动转文件", description = "大段粘贴转为附件")
    FluxToggle(checked = toggleOff, onCheckedChange = { toggleOff = it }, title = "始终直接粘贴")
    FluxToggle(checked = false, onCheckedChange = {}, title = "禁用开关", enabled = false)
    Row(horizontalArrangement = Arrangement.spacedBy(16.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxRadio(selected = true)
        FluxRadio(selected = false)
        FluxCheckbox(checked = checkbox, onCheckedChange = { checkbox = it }, label = "记住这台设备")
        FluxCheckbox(checked = false, onCheckedChange = {})
    }
    Row(horizontalArrangement = Arrangement.spacedBy(16.dp), verticalAlignment = Alignment.CenterVertically) {
        FluxSwatch(Color(0xFFAE4535), selected = true, onClick = {})
        FluxSwatch(Color(0xFF455F6D), selected = false, onClick = {})
        FluxSwatch(Color(0xFFF5F1EA), selected = true, onClick = {}, variant = FluxSwatchVariant.Rect)
    }
}

@Composable
private fun ListGallery() {
    FluxSectionHeader("最近", actionText = "全部", onAction = {})
    FluxSectionHeader("创建", note = "普通一对一对话")
    FluxSettingRow(FluxIcons.person, "账号", onClick = {}, subtitle = "已登录", valueText = "管理")
    FluxSettingRow(FluxIcons.moon, "外观", onClick = {}, subtitle = "跟随系统")
    FluxSettingRow(FluxIcons.key, "密钥", onClick = {}, isLast = true)
    FluxOptionRow("跟随系统", selected = true, onClick = {}, description = "随系统深浅色切换")
    FluxOptionRow("深色", selected = false, onClick = {}, description = "始终使用暖炭深色")
    FluxOptionRow("授权失效", selected = false, onClick = {}, selectable = false, statusText = "请先重新授权", statusTone = FluxChipTone.Error, isLast = true)
}

@Composable
private fun ComposerGallery() {
    var text by remember { mutableStateOf("") }
    ComposerSurface(
        field = {
            androidx.compose.foundation.text.BasicTextField(
                value = text,
                onValueChange = { text = it },
                textStyle = FluxTheme.type.bodyS.copy(color = FluxTheme.colors.ink),
                decorationBox = { inner ->
                    Box {
                        if (text.isEmpty()) {
                            Text("输入消息", style = FluxTheme.type.bodyS, color = FluxTheme.colors.secondary)
                        }
                        inner()
                    }
                },
            )
        },
        chipsSlot = {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FluxRequestTag("技能：周报", onRemove = {})
                FluxRequestTag("自动使用：搜索", tone = FluxChipTone.Neutral)
            }
        },
        engineBarSlot = {
            FluxEngineBar {
                FluxEngineChip("执行 Agent", "Claude", onClick = {}, modifier = Modifier.weight(1f))
                FluxEngineChip("模型", "Opus", onClick = {}, modifier = Modifier.weight(1f))
                FluxEngineChip("思考", "高", onClick = {}, modifier = Modifier.weight(1f))
            }
        },
        hintSlot = { FluxComposerHint("只切换下一次请求，不替换正在进行的任务。") },
        attachmentsSlot = {
            FluxComposerAttachmentRow {
                FluxStatusChip("附件 1")
                FluxStatusChip("附件 2")
            }
        },
        leading = {
            Row {
                FluxComposerLeadingAction(FluxIcons.plus, "添加技能、连接器或附件", onClick = {})
                FluxComposerLeadingAction(FluxIcons.mic, "端侧语音转文字", onClick = {})
            }
        },
        trailing = {
            FluxComposerSendButton(canSend = text.isNotEmpty(), onClick = {})
        },
    )
    Spacer(modifier = Modifier.height(8.dp))
    ComposerSurface(
        field = { Text("发送中…", style = FluxTheme.type.bodyS, color = FluxTheme.colors.secondary) },
        trailing = { FluxComposerSendButton(canSend = true, sending = true, onClick = {}) },
    )
}

@Composable
private fun OverlayGallery() {
    PreviewTile("遮罩") {
        Box(modifier = Modifier.fillMaxWidth().height(120.dp)) {
            FluxScrim(onClick = {})
        }
    }
    PreviewTile("锚定轻弹层") {
        FluxAnchoredPopover(visible = true, onDismiss = {}, inlinePreview = true) {
            Text("助理空间", style = FluxTheme.type.titleS, color = FluxTheme.colors.ink)
            FluxOptionRow("主助理", selected = true, onClick = {}, description = "全局总管")
            FluxOptionRow("星尘", selected = false, onClick = {}, description = "项目助理", isLast = true)
        }
    }
    PreviewTile("下拉菜单") {
        FluxMenu(
            visible = true,
            items = listOf(
                FluxMenuItem("全部设备", FluxIcons.folder),
                FluxMenuItem("工作室电脑", FluxIcons.person),
                FluxMenuItem("删除对话", FluxIcons.close, danger = true),
            ),
            onItemClick = {},
            onDismiss = {},
            selectedIndex = 1,
            inlinePreview = true,
        )
    }
    PreviewTile("输入区浮层") {
        FluxComposerPopover(visible = true, title = "执行 Agent 与模型", onClose = {}, inlinePreview = true) {
            Text("内容插槽", style = FluxTheme.type.body, color = FluxTheme.colors.ink)
        }
    }
    PreviewTile("确认面板") {
        Box(modifier = Modifier.fillMaxWidth().height(360.dp)) {
            FluxConfirmPanel(
                visible = true,
                title = "重新执行这一轮？",
                body = "当前任务仍在进行，重新执行会停止当前轮次。",
                confirmText = "继续执行",
                onConfirm = {},
                cancelText = "取消",
                onCancel = {},
            )
        }
    }
    PreviewTile("通用对话框") {
        Box(modifier = Modifier.fillMaxWidth().height(360.dp)) {
            FluxDialog(
                visible = true,
                title = "删除这条对话？",
                body = "删除后无法恢复，关联创作不会删除。",
                primaryText = "删除",
                onPrimary = {},
                secondaryText = "保留",
                onSecondary = {},
                cancelText = "取消",
                onCancel = {},
                danger = true,
                dismissOnOutside = false,
            )
        }
    }
    PreviewTile("Toast") {
        Column {
            FluxToast("已复制", status = FluxToastStatus.Success)
            Spacer(modifier = Modifier.height(6.dp))
            FluxToast("发送失败", status = FluxToastStatus.Error, actionText = "重试", onAction = {})
        }
    }
}

@Composable
private fun MessageGallery() {
    FluxTimeDivider("今天 10:18")
    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
        FluxUserMessageBubble("帮我整理这周的进度", attachments = listOf(FluxMessageAttachment("周报.md", "12 KB")))
    }
    FluxReplyBlock(speaker = "Claude", status = "已完成") {
        Text("已经整理好了。", style = FluxTheme.type.body, color = FluxTheme.colors.ink)
    }
    FluxReplyBlock(speaker = "主助理", status = "回复中…", assistant = true) {
        FluxSkeletonMessageLines()
    }
    FluxSystemStatusLine("已切换到 Codex", icon = FluxIcons.refresh)
    Spacer(modifier = Modifier.height(8.dp))
    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
        FluxFailedMessageBubble("这条没有发出去", status = "未发送", onRetry = {})
    }
    FluxSummaryCard("前情摘要 · 来自「重构导航」", "上一轮对话确定了导航结构与返回栈规则。", expanded = false, onToggleExpand = {})
    Spacer(modifier = Modifier.height(8.dp))
    ComputerOfflineNotice()
    Spacer(modifier = Modifier.height(8.dp))
    FluxSkeletonMessageLines()
    FluxSkeletonBlock(widthFraction = 1f, height = 48.dp)
}
