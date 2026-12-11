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
import androidx.compose.runtime.LaunchedEffect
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
import top.qiuli55.flux.mobile.data.ChatSendPreferences
import top.qiuli55.flux.mobile.data.FluxEnv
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
    var sendSettingsOpen by remember(accountName, accountEmail, deviceName) { mutableStateOf(false) }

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
        FluxSettingRow(FluxIcons.settings, "交互偏好", onOpenSettings, subtitle = "触感反馈与减少动态")
        FluxSettingRow(
            FluxIcons.moon, "外观与偏好", { appearanceOpen = true },
            subtitle = paperThemeLabel(currentMode),
        )
        FluxSettingRow(FluxIcons.shield, "账号与安全", onOpenAccountSecurity, subtitle = "查看登录与安全设定")
        FluxSettingRow(FluxIcons.person, "账号发送设置", { sendSettingsOpen = true }, subtitle = "执行中发送消息")
        FluxSettingRow(
            FluxIcons.settings, "设备与连接", onOpenDevices,
            subtitle = if (deviceCount > 0) "当前设备 · $deviceName" else "查看账号下的设备",
        )
        FluxSettingRow(FluxIcons.globe, "内置浏览器", onOpenBrowser, subtitle = "打开网页或链接")
        FluxSettingRow(
            FluxIcons.download, "检查更新", onCheckUpdate,
            subtitle = "从 GitHub 获取新版本", valueText = "v$version", isLast = true,
        )
    }

    if (sendSettingsOpen) ChatSendSettings { sendSettingsOpen = false }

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
private fun ChatSendSettings(onDismiss: () -> Unit) {
    var loaded by remember { mutableStateOf<ChatSendPreferences?>(null) }
    var message by remember { mutableStateOf("正在读取设置…") }
    var saving by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) {
        try {
            loaded = FluxEnv.api(FluxEnv.configWithFreshToken()).chatSendPreferences()
            message = ""
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (_: Exception) {
            message = "无法读取当前节点的账号设置"
        }
    }
    SheetFrame(onDismiss = onDismiss, maxHeightFraction = .55f) {
        Text(
            "执行中发送消息",
            modifier = Modifier.padding(horizontal = 20.dp, vertical = 16.dp),
            style = FluxTheme.type.titleL,
            color = FluxTheme.colors.ink,
        )
        for ((mode, title) in listOf("queue" to "排队", "interrupt" to "插队")) {
            FluxSettingRow(
                FluxIcons.person, title,
                onClick = {
                    val previous = loaded
                    if (!saving && previous != null && mode != previous.mode) {
                        saving = true
                        scope.launch {
                            try {
                                loaded = FluxEnv.api(FluxEnv.configWithFreshToken())
                                    .saveChatSendPreferences(mode, previous.revision)
                                message = ""
                            } catch (e: kotlinx.coroutines.CancellationException) {
                                throw e
                            } catch (_: Exception) {
                                message = "设置未同步，请关闭后重试"
                            } finally {
                                saving = false
                            }
                        }
                    }
                },
                subtitle = if (mode == "queue") "等当前回复结束后依次发送" else "等安全时点再交给下一条",
                valueText = if (loaded?.mode == mode) "已选中" else null,
                showArrow = false,
            )
        }
        if (message.isNotEmpty()) {
            Text(message, modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp))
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
    "订阅与账号", "连接器", "模型与密钥", "交互偏好", "外观与偏好",
    "账号与安全", "设备与连接", "内置浏览器", "检查更新",
)
