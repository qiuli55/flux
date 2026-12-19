package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.clickable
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
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.WorkspacePremium
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.data.ClaudeAccountStatus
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
    onRefresh: () -> Unit,
    profiles: Map<SubscriptionRuntime, List<SubscriptionProfile>>,
) {
    Column(Modifier.fillMaxSize()) {
        Row(
            Modifier
                .fillMaxWidth()
                .padding(start = 16.dp, end = 16.dp, top = extraTop + 6.dp, bottom = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (showBack) {
                RoundIconButton(
                    Icons.Outlined.ArrowBack,
                    onBack,
                    size = 34.dp,
                    iconSize = 16.dp,
                    contentDescription = "返回",
                )
                Spacer(Modifier.width(10.dp))
            }
            Label(
                "订阅与账号",
                22f,
                V2Colors.ink(.95f),
                FontWeight.Bold,
                modifier = Modifier.weight(1f),
            )
            Icon(
                Icons.Outlined.WorkspacePremium,
                contentDescription = null,
                tint = V2Colors.ink(.38f),
                modifier = Modifier.size(22.dp),
            )
        }
        Column(Modifier.verticalScroll(rememberScrollState()).padding(20.dp)) {
            Label("在电脑端「设置 → 执行 Agent」登录和管理订阅。手机连接该电脑后，在对话的模型列表选择账号。", 14f, V2Colors.ink(.7f))
            for (runtime in SubscriptionRuntime.entries) {
                val codex = runtime == SubscriptionRuntime.CODEX
                val connected = if (codex) codexAccount?.loggedIn else claudeAccount?.loggedIn
                Spacer(Modifier.height(24.dp))
                Label(SUBSCRIPTION_PROVIDERS[runtime.ordinal], 18f, V2Colors.ink, FontWeight.Bold)
                val status = when (connected) {
                    true -> "已连接"
                    false -> "未登录"
                    null -> "状态未知"
                }
                Label("默认账号 · $status", 14f, V2Colors.ink(.7f), modifier = Modifier.padding(vertical = 10.dp))
                profiles[runtime].orEmpty().forEach { profile ->
                    val state = if (profile.loggedIn) "已连接" else "请在电脑端登录"
                    Label("${profile.name} · $state", 14f, V2Colors.ink(.8f), modifier = Modifier.padding(vertical = 8.dp))
                }
            }
            Label("刷新账号", 15f, V2Colors.accent, FontWeight.SemiBold,
                modifier = Modifier.clickable(onClick = onRefresh).padding(vertical = 20.dp))
        }
    }
}
