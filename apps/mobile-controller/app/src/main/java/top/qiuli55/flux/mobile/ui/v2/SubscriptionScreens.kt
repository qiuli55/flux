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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxChipTone
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxStatusChip
import top.qiuli55.flux.mobile.core.designsystem.component.header.FluxDetailHeader
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.data.ClaudeAccountStatus
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.BuiltinModelStatus
import top.qiuli55.flux.mobile.data.builtinBalanceLabel
import top.qiuli55.flux.mobile.data.builtinStateLabel
import top.qiuli55.flux.mobile.data.CodexAccountStatus
import top.qiuli55.flux.mobile.data.SubscriptionProfile
import top.qiuli55.flux.mobile.data.SubscriptionRuntime

internal val SUBSCRIPTION_PROVIDERS = SubscriptionRuntime.entries.map {
    when (it) {
        SubscriptionRuntime.CODEX -> "ChatGPT"
        SubscriptionRuntime.CLAUDE -> "Claude Code"
    }
}

@Composable
fun SubscriptionsScreen(
    codexAccount: CodexAccountStatus?,
    claudeAccount: ClaudeAccountStatus?,
    extraTop: Dp,
    showBack: Boolean,
    onBack: () -> Unit,
    profiles: Map<SubscriptionRuntime, List<SubscriptionProfile>>,
    account: AccountSession? = null,
    builtinStatus: BuiltinModelStatus? = null,
    builtinLoading: Boolean = false,
    builtinError: String? = null,
    onOpenBuiltinAction: (String) -> Unit = {},
    onRefreshBuiltin: () -> Unit = {},
) {
    Column(Modifier.fillMaxSize().padding(top = extraTop)) {
        FluxDetailHeader(
            title = "订阅与账号",
            onBack = if (showBack) onBack else null,
        )
        Column(
            Modifier
                .weight(1f)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp),
        ) {
            Spacer(Modifier.height(18.dp))
            BuiltinAccountCard(account, builtinStatus, builtinLoading, builtinError, onOpenBuiltinAction, onRefreshBuiltin)
            Spacer(Modifier.height(24.dp))
            Text("订阅来源", style = FluxTheme.type.label, color = FluxTheme.colors.ink)
            Spacer(Modifier.height(6.dp))
            Text(
                "查看电脑端已配置的订阅。登录和授权请在电脑端「设置 → 执行 Agent」完成。",
                style = FluxTheme.type.caption,
                color = FluxTheme.colors.secondary,
            )
            Spacer(Modifier.height(16.dp))
            SubscriptionRuntime.entries.forEachIndexed { index, runtime ->
                val connected = when (runtime) {
                    SubscriptionRuntime.CODEX -> codexAccount?.loggedIn
                    SubscriptionRuntime.CLAUDE -> claudeAccount?.loggedIn
                }
                SubscriptionProviderCard(
                    name = SUBSCRIPTION_PROVIDERS[index],
                    connected = connected,
                    profiles = profiles[runtime].orEmpty(),
                )
                if (runtime != SubscriptionRuntime.entries.last()) {
                    Spacer(Modifier.height(14.dp))
                }
            }
            Spacer(Modifier.height(18.dp))
            Text(
                "连接电脑后，可在对话的模型列表中选择这些账号。",
                style = FluxTheme.type.caption,
                color = FluxTheme.colors.secondary,
            )
            Spacer(Modifier.height(28.dp))
        }
    }
}

@Composable
private fun BuiltinAccountCard(
    account: AccountSession?,
    status: BuiltinModelStatus?,
    loading: Boolean,
    error: String?,
    onOpenAction: (String) -> Unit,
    onRefresh: () -> Unit,
) {
    val colors = FluxTheme.colors
    Column(
        Modifier.fillMaxWidth().background(colors.surface, FluxTheme.shapes.r18)
            .border(1.dp, colors.line, FluxTheme.shapes.r18).padding(16.dp),
    ) {
        Text("Flux 内置模型", style = FluxTheme.type.titleM, color = colors.ink)
        Spacer(Modifier.height(4.dp))
        Text(
            account?.displayName?.takeIf { it.isNotBlank() } ?: account?.username ?: "登录 Flux 后自动开通",
            style = FluxTheme.type.caption,
            color = colors.secondary,
        )
        Spacer(Modifier.height(16.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("账号余额", style = FluxTheme.type.meta, color = colors.secondary)
                Spacer(Modifier.height(4.dp))
                Text(
                    if (account == null) "暂不可用" else builtinBalanceLabel(status),
                    style = FluxTheme.type.titleL,
                    color = colors.ink,
                )
            }
            FluxStatusChip(
                text = if (account == null) "未登录" else builtinStateLabel(status, loading),
                tone = when {
                    status?.hasInsufficientBalance == true || error != null -> FluxChipTone.Warn
                    status?.isReady == true -> FluxChipTone.Success
                    else -> FluxChipTone.Neutral
                },
            )
        }
        if (error != null) {
            Spacer(Modifier.height(10.dp))
            Text(error, style = FluxTheme.type.caption, color = colors.secondary)
        } else if (status?.reason?.isNotBlank() == true && !status.isReady) {
            Spacer(Modifier.height(10.dp))
            Text(status.reason, style = FluxTheme.type.caption, color = colors.secondary)
        }
        val actions = listOfNotNull(
            status?.rechargeUrl?.let { "充值" to it },
            status?.usageRecordsUrl?.let { "消费记录" to it },
        )
        if (account != null && (status == null || status.canRefresh || error != null)) {
            Spacer(Modifier.height(10.dp))
            Text(
                "刷新状态",
                style = FluxTheme.type.label,
                color = colors.accent,
                modifier = Modifier.clickable(enabled = !loading, onClick = onRefresh).padding(vertical = 6.dp),
            )
        }
        if (actions.isNotEmpty()) {
            Spacer(Modifier.height(14.dp))
            Row {
                actions.forEachIndexed { index, action ->
                    if (index > 0) Spacer(Modifier.width(20.dp))
                    Text(
                        action.first,
                        style = FluxTheme.type.label,
                        color = colors.accent,
                        modifier = Modifier.clickable { onOpenAction(action.second) }.padding(vertical = 6.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun SubscriptionProviderCard(
    name: String,
    connected: Boolean?,
    profiles: List<SubscriptionProfile>,
) {
    val colors = FluxTheme.colors
    val shape = FluxTheme.shapes.r18
    Column(
        Modifier
            .fillMaxWidth()
            .background(colors.surface, shape)
            .border(1.dp, colors.line, shape)
            .padding(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier.size(42.dp).background(colors.accentBg, FluxTheme.shapes.r12),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = FluxIcons.person,
                    contentDescription = null,
                    tint = colors.accent,
                    modifier = Modifier.size(22.dp),
                )
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(
                    text = name,
                    style = FluxTheme.type.titleM,
                    color = colors.ink,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(Modifier.height(3.dp))
                Text(
                    text = "默认账号",
                    style = FluxTheme.type.meta,
                    color = colors.secondary,
                )
            }
            Spacer(Modifier.width(8.dp))
            FluxStatusChip(
                text = subscriptionStatusLabel(connected),
                tone = when (connected) {
                    true -> FluxChipTone.Success
                    false -> FluxChipTone.Neutral
                    null -> FluxChipTone.Warn
                },
            )
        }
        Spacer(Modifier.height(14.dp))
        Box(Modifier.fillMaxWidth().height(1.dp).background(colors.line))
        Spacer(Modifier.height(12.dp))
        Text(
            text = "账号配置 · ${profiles.size}",
            style = FluxTheme.type.metaStrong,
            color = colors.secondary,
        )
        if (profiles.isEmpty()) {
            Spacer(Modifier.height(10.dp))
            Text(
                text = "电脑端还没有添加账号配置",
                style = FluxTheme.type.caption,
                color = colors.secondary,
            )
        } else {
            profiles.forEach { profile ->
                Spacer(Modifier.height(12.dp))
                SubscriptionProfileRow(profile)
            }
        }
    }
}

@Composable
private fun SubscriptionProfileRow(profile: SubscriptionProfile) {
    val colors = FluxTheme.colors
    Row(
        Modifier.fillMaxWidth().background(colors.subtle, FluxTheme.shapes.r12).padding(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(
                text = profile.name.ifBlank { "未命名账号" },
                style = FluxTheme.type.labelXs,
                color = colors.ink,
            )
            if (profile.models.isNotEmpty()) {
                Spacer(Modifier.height(5.dp))
                Text(
                    text = profile.models.joinToString(" · "),
                    style = FluxTheme.type.meta,
                    color = colors.secondary,
                )
            }
        }
        Spacer(Modifier.width(10.dp))
        FluxStatusChip(
            text = if (profile.loggedIn) "已连接" else "电脑端登录",
            tone = if (profile.loggedIn) FluxChipTone.Success else FluxChipTone.Neutral,
        )
    }
}

internal fun subscriptionStatusLabel(connected: Boolean?): String = when (connected) {
    true -> "已连接"
    false -> "未登录"
    null -> "状态未知"
}
