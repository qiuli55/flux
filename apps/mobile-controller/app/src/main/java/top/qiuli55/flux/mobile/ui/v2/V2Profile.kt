package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.core.datastore.FluxDataStores
import top.qiuli55.flux.mobile.core.datastore.ThemeMode
import top.qiuli55.flux.mobile.core.designsystem.component.header.FluxRootHeader
import top.qiuli55.flux.mobile.core.designsystem.component.list.FluxSettingRow
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

@Composable
fun V2ProfileScreen(
    accountName: String,
    deviceName: String,
    deviceCount: Int,
    version: String,
    connectorCount: Int,
    subscriptionCount: Int,
    extraTop: Dp,
    onOpenDevices: () -> Unit,
    onOpenConnectors: () -> Unit,
    onOpenSubscriptions: () -> Unit,
    onOpenKeys: () -> Unit,
    onOpenBrowser: () -> Unit,
    onOpenAccountSecurity: () -> Unit,
    onOpenSettings: () -> Unit,
    onCheckUpdate: () -> Unit,
    accountEmail: String = "",
) {
    val context = LocalContext.current
    val preferences = remember(context) { FluxDataStores.app(context) }
    val currentMode by preferences.themeMode.collectAsStateWithLifecycle(ThemeMode.SYSTEM)
    val scope = rememberCoroutineScope()
    var appearanceOpen by rememberSaveable { mutableStateOf(false) }
    var licensesOpen by rememberSaveable { mutableStateOf(false) }
    var diagnosticsOpen by remember { mutableStateOf(false) }
    var teamOpen by rememberSaveable { mutableStateOf(false) }
    var moreSettingsOpen by rememberSaveable { mutableStateOf(false) }

    Column(
        Modifier
            .fillMaxSize()
            .padding(top = extraTop)
            .verticalScroll(rememberScrollState())
            .padding(bottom = 24.dp),
    ) {
        FluxRootHeader(
            title = "我的",
            subtitle = "把日常的偏好，安放妥当。",
            actionIcon = FluxIcons.settings,
            actionDescription = "外观与偏好",
            onAction = { appearanceOpen = true },
        )
        PaperAccountCard(
            name = accountName,
            detail = accountEmail.ifBlank { "当前设备 · $deviceName" },
            onClick = onOpenAccountSecurity,
        )
        Spacer(Modifier.height(12.dp))
        FluxSettingRow(
            FluxIcons.person, "订阅与账号", onOpenSubscriptions,
            subtitle = if (subscriptionCount > 0) "$subscriptionCount 个已登录" else "查看可用的订阅来源",
        )
        FluxSettingRow(
            FluxIcons.link, "连接器", onOpenConnectors,
            subtitle = if (connectorCount > 0) "$connectorCount 个已连接" else "GitHub 与 MCP",
        )
        FluxSettingRow(FluxIcons.key, "模型与密钥", onOpenKeys, subtitle = "管理密钥与连通性检查")
        FluxSettingRow(
            FluxIcons.settings, "更多设置", { moreSettingsOpen = true },
            subtitle = "团队、设备、外观、交互偏好与更新", isLast = true,
        )
    }

    if (moreSettingsOpen) {
        SheetFrame(onDismiss = { moreSettingsOpen = false }, maxHeightFraction = .9f) {
            Text(
                "更多设置",
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 16.dp),
                style = FluxTheme.type.titleL,
                color = FluxTheme.colors.ink,
            )
            Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) {
                FluxSettingRow(FluxIcons.person, "团队模式", { teamOpen = true }, subtitle = "子 Agent 池与并发上限")
                FluxSettingRow(
                    FluxIcons.settings, "设备与连接", onOpenDevices,
                    subtitle = if (deviceCount > 0) "当前设备 · $deviceName" else "查看账号下的设备",
                )
                FluxSettingRow(
                    FluxIcons.moon, "外观与偏好", { appearanceOpen = true },
                    subtitle = paperThemeLabel(currentMode),
                )
                FluxSettingRow(FluxIcons.settings, "交互偏好", onOpenSettings, subtitle = "听写术语、触感与消息偏好")
                FluxSettingRow(FluxIcons.shield, "诊断与日志", { diagnosticsOpen = true }, subtitle = "仅保留本机最近一次崩溃，不自动上传")
                FluxSettingRow(FluxIcons.shield, "账号与安全", onOpenAccountSecurity, subtitle = "查看登录与安全设定")
                FluxSettingRow(FluxIcons.globe, "内置浏览器", onOpenBrowser, subtitle = "打开网页或链接")
                FluxSettingRow(FluxIcons.doc, "开源许可", { licensesOpen = true }, subtitle = "Flux 与第三方组件的许可说明")
                FluxSettingRow(
                    FluxIcons.download, "检查更新", onCheckUpdate,
                    subtitle = "从 GitHub 获取新版本", valueText = "v$version", isLast = true,
                )
            }
        }
    }

    if (licensesOpen) OpenSourceDialog { licensesOpen = false }
    if (diagnosticsOpen) LocalDiagnosticsDialog { diagnosticsOpen = false }
    if (teamOpen) {
        TeamSettingsSheet(onDismiss = { teamOpen = false })
    }

    if (appearanceOpen) {
        SheetFrame(onDismiss = { appearanceOpen = false }, maxHeightFraction = .65f) {
            Text(
                "外观与偏好",
                modifier = Modifier.padding(horizontal = 20.dp, vertical = 16.dp),
                style = FluxTheme.type.titleL,
                color = FluxTheme.colors.ink,
            )
            ThemeMode.entries.forEach { mode ->
                FluxSettingRow(
                    icon = when (mode) {
                        ThemeMode.SYSTEM -> FluxIcons.settings
                        ThemeMode.LIGHT -> FluxIcons.sun
                        ThemeMode.DARK -> FluxIcons.moon
                    },
                    title = paperThemeLabel(mode),
                    onClick = {
                        scope.launch {
                            try {
                                preferences.setThemeMode(mode)
                            } catch (_: java.io.IOException) {
                                android.widget.Toast.makeText(context, "无法保存外观设置，请重试", android.widget.Toast.LENGTH_SHORT).show()
                            }
                        }
                    },
                    valueText = if (currentMode == mode) "已选中" else null,
                    valueColor = FluxTheme.colors.accent,
                    showArrow = false,
                    isLast = mode == ThemeMode.DARK,
                )
            }
        }
    }
}

@Composable
private fun PaperAccountCard(name: String, detail: String, onClick: () -> Unit) {
    val colors = FluxTheme.colors
    val shape = FluxTheme.shapes.r20
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 20.dp).clip(shape)
            .background(colors.surface).border(1.dp, colors.line, shape)
            .clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 18.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier.size(64.dp).background(colors.accentBg, FluxTheme.shapes.r20),
            contentAlignment = Alignment.Center,
        ) {
            Text(name.trim().take(1).ifBlank { "F" }.uppercase(), style = FluxTheme.type.serifHeadline, color = colors.accent)
        }
        Spacer(Modifier.width(16.dp))
        Column(Modifier.weight(1f)) {
            Text(name, style = FluxTheme.type.titleL, color = colors.ink, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(6.dp))
            Text(detail, style = FluxTheme.type.caption, color = colors.secondary, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Spacer(Modifier.width(8.dp))
        Icon(FluxIcons.next, null, tint = colors.secondary)
    }
}

private fun paperThemeLabel(mode: ThemeMode): String = when (mode) {
    ThemeMode.SYSTEM -> "跟随系统"
    ThemeMode.LIGHT -> "浅色"
    ThemeMode.DARK -> "深色"
}

internal val PROFILE_SETTINGS_TITLES = listOf(
    "订阅与账号", "连接器", "模型与密钥", "更多设置",
)

internal val PROFILE_MORE_SETTINGS_TITLES = listOf(
    "团队模式", "设备与连接", "外观与偏好", "交互偏好", "诊断与日志",
    "账号与安全", "内置浏览器", "开源许可", "检查更新",
)
