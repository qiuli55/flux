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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Link
import androidx.compose.material.icons.outlined.Logout
import androidx.compose.material.icons.outlined.SmartToy
import androidx.compose.material.icons.outlined.WorkspacePremium
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.data.ClaudeAccountStatus
import top.qiuli55.flux.mobile.data.ClaudeLoginSession
import top.qiuli55.flux.mobile.data.CodexAccountStatus
import top.qiuli55.flux.mobile.data.CodexLoginSession
import top.qiuli55.flux.mobile.data.GeminiAccountStatus
import top.qiuli55.flux.mobile.data.GeminiLoginSession

/** 统一订阅入口的文案（测试锁定三家订阅都从这里进）。 */
internal val SUBSCRIPTION_PROVIDERS = listOf("ChatGPT", "Claude Code", "Gemini")

// ---------------------------------------------------------------- 页面

@Composable
fun SubscriptionsScreen(
    codexAccount: CodexAccountStatus?,
    codexLogin: CodexLoginSession?,
    codexLoading: Boolean,
    claudeAccount: ClaudeAccountStatus?,
    claudeLogin: ClaudeLoginSession?,
    claudeLoading: Boolean,
    extraTop: Dp,
    showBack: Boolean,
    onBack: () -> Unit,
    onRefresh: () -> Unit,
    onCodexLogin: () -> Unit,
    onCodexLogout: () -> Unit,
    onOpenCodexUrl: (String) -> Unit,
    onClaudeLogin: () -> Unit,
    onClaudeLogout: () -> Unit,
    onSubmitClaudeCode: (loginId: String, code: String, onResult: (String?) -> Unit) -> Unit,
    onOpenClaudeUrl: (String) -> Unit,
    geminiAccount: GeminiAccountStatus?,
    geminiLogin: GeminiLoginSession?,
    geminiLoading: Boolean,
    geminiProjectSaving: Boolean,
    onGeminiLogin: () -> Unit,
    onGeminiLogout: () -> Unit,
    onOpenGeminiUrl: (String) -> Unit,
    onOpenGeminiApiKey: () -> Unit,
    onSaveGeminiProject: (projectId: String, location: String, onResult: (String?) -> Unit) -> Unit,
) {
    LaunchedEffect(Unit) { onRefresh() }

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
        Label(
            "在手机发起登录，电脑上的 Agent 直接用这份订阅跑任务。",
            12f,
            V2Colors.ink(.42f),
            modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp),
        )

        Column(
            Modifier
                .weight(1f)
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(bottom = 24.dp),
        ) {
            Spacer(Modifier.height(10.dp))
            WhiteCard(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                CodexAccountHeader(account = codexAccount, login = codexLogin, loading = codexLoading)
                ThinDivider(V2Colors.ink(.05f))
                if (codexAccount?.loggedIn == true) {
                    SettingsActionRow(
                        icon = Icons.Outlined.Logout,
                        title = "退出 ChatGPT 账号",
                        description = "退出后 Codex Run 不再使用订阅额度",
                        danger = true,
                        onClick = onCodexLogout,
                    )
                } else {
                    SettingsActionRow(
                        icon = Icons.Outlined.Link,
                        title = if (codexLoading) "正在启动登录…" else "登录 ChatGPT",
                        description = "打开授权页输入设备码，用订阅额度执行任务",
                        danger = false,
                        onClick = onCodexLogin,
                    )
                }
                if (codexLogin != null && (codexLogin.isPending || codexLogin.status == "failed")) {
                    ThinDivider(V2Colors.ink(.05f))
                    CodexLoginPanel(codexLogin, onOpenUrl = onOpenCodexUrl)
                }
            }

            Spacer(Modifier.height(12.dp))
            WhiteCard(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                ClaudeAccountHeader(
                    account = claudeAccount,
                    login = claudeLogin,
                    loading = claudeLoading,
                )
                ThinDivider(V2Colors.ink(.05f))
                if (claudeAccount?.loggedIn == true) {
                    SettingsActionRow(
                        icon = Icons.Outlined.Logout,
                        title = "退出 Claude Code 订阅",
                        description = "退出后 Run 不再注入这份订阅；仍可使用密钥库",
                        danger = true,
                        onClick = onClaudeLogout,
                    )
                } else {
                    SettingsActionRow(
                        icon = Icons.Outlined.Link,
                        title = if (claudeLoading) "正在启动登录…" else "登录 Claude Code",
                        description = "官方 setup-token：浏览器授权后把授权码粘回来",
                        danger = false,
                        onClick = onClaudeLogin,
                    )
                }
                if (claudeLogin != null &&
                    (claudeLogin.isPending || claudeLogin.status == "failed")
                ) {
                    ThinDivider(V2Colors.ink(.05f))
                    ClaudeLoginPanel(
                        session = claudeLogin,
                        loading = claudeLoading,
                        onOpenUrl = onOpenClaudeUrl,
                        onSubmitCode = onSubmitClaudeCode,
                    )
                }
            }

            Spacer(Modifier.height(12.dp))
            WhiteCard(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                GeminiAccountHeader(
                    account = geminiAccount,
                    login = geminiLogin,
                    loading = geminiLoading,
                )
                ThinDivider(V2Colors.ink(.05f))
                if (geminiAccount?.loggedIn == true) {
                    SettingsActionRow(
                        icon = Icons.Outlined.Logout,
                        title = "退出 Gemini 企业账号",
                        description = "退出后所有端都显示未连接；个人 API Key 仍保留在密钥库",
                        danger = true,
                        onClick = onGeminiLogout,
                    )
                } else {
                    SettingsActionRow(
                        icon = Icons.Outlined.Link,
                        title = "保存 Gemini API Key（个人用户）",
                        description = "打开密钥库：使用 Google AI Studio 官方 API Key，不是 Antigravity 登录",
                        danger = false,
                        onClick = onOpenGeminiApiKey,
                    )
                    ThinDivider(V2Colors.ink(.05f))
                    SettingsActionRow(
                        icon = Icons.Outlined.WorkspacePremium,
                        title = if (geminiLoading) "正在启动登录…" else "登录企业 Google Cloud 账号",
                        description = "仅企业 Gemini Code Assist / Vertex；不是个人 Antigravity 订阅",
                        danger = false,
                        onClick = onGeminiLogin,
                    )
                }
                GeminiPersonalNote(
                    account = geminiAccount,
                    onOpenUrl = onOpenGeminiUrl,
                )
                if (geminiAccount?.status == "needs_project") {
                    ThinDivider(V2Colors.ink(.05f))
                    GeminiProjectPanel(
                        account = geminiAccount,
                        saving = geminiProjectSaving,
                        onSave = onSaveGeminiProject,
                    )
                }
                if (geminiLogin != null &&
                    (geminiLogin.isPending || geminiLogin.status == "failed")
                ) {
                    ThinDivider(V2Colors.ink(.05f))
                    GeminiLoginPanel(geminiLogin, onOpenUrl = onOpenGeminiUrl)
                }
            }

            Spacer(Modifier.height(12.dp))
            WhiteCard(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Row(Modifier.fillMaxWidth().padding(16.dp)) {
                    Icon(
                        Icons.Outlined.SmartToy,
                        contentDescription = null,
                        tint = V2Colors.ink(.42f),
                        modifier = Modifier.size(17.dp),
                    )
                    Spacer(Modifier.width(10.dp))
                    Label(
                        "订阅登录态保存在电脑上的 Flux 隔离目录，Run 时才注入对应 Agent；" +
                            "手机上只是发起授权，不会把令牌留在 App 里。",
                        10.5f,
                        V2Colors.ink(.40f),
                    )
                }
            }
        }
    }
}

// ---------------------------------------------------------------- ChatGPT / Codex

private fun codexPlanLabel(plan: String?): String = when (plan?.lowercase()) {
    "plus" -> "Plus"
    "pro" -> "Pro"
    "team", "business" -> "Team"
    "enterprise" -> "Enterprise"
    "edu", "education" -> "Edu"
    "free" -> "Free"
    null, "" -> "账号"
    else -> plan.replaceFirstChar { it.uppercase() }
}

@Composable
private fun CodexAccountHeader(
    account: CodexAccountStatus?,
    login: CodexLoginSession?,
    loading: Boolean,
) {
    val loggedIn = account?.loggedIn == true
    val plan = codexPlanLabel(account?.plan)
    val subtitle = when {
        loggedIn && account?.plan == "free" -> "Free 套餐 · 本地 Codex 用 GPT-5.6 Luna（额度较少）"
        loggedIn -> account?.email ?: "已连接 ChatGPT 账号"
        login?.isPending == true -> "等待浏览器授权…"
        loading -> "读取账号状态…"
        account == null -> "账号状态暂不可用"
        else -> "未登录 · 登录后使用订阅额度"
    }
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Outlined.SmartToy,
            contentDescription = null,
            tint = V2Colors.ink(.55f),
            modifier = Modifier.size(17.dp),
        )
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Label("ChatGPT 账号", 13.5f, V2Colors.ink(.90f))
            Spacer(Modifier.height(2.dp))
            Label(subtitle, 10f, V2Colors.ink(.36f), maxLines = 2)
        }
        if (loggedIn) {
            Box(
                Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(
                        if (account?.plan == "free") {
                            V2Colors.ink(.07f)
                        } else {
                            V2Colors.accent.copy(alpha = .12f)
                        },
                    )
                    .padding(horizontal = 7.dp, vertical = 3.dp),
            ) {
                Label(
                    plan,
                    9.5f,
                    if (account?.plan == "free") V2Colors.ink(.42f) else V2Colors.accent,
                    FontWeight.SemiBold,
                )
            }
        }
    }
}

@Composable
private fun CodexLoginPanel(session: CodexLoginSession, onOpenUrl: (String) -> Unit) {
    val clipboard = LocalClipboardManager.current
    var copied by remember(session.code) { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp)) {
        if (session.status == "failed") {
            Label("登录失败", 11f, V2Colors.rose, FontWeight.Medium)
            Spacer(Modifier.height(4.dp))
            Label(session.message.ifBlank { "codex 登录进程已退出" }, 9.5f, V2Colors.ink(.38f))
            return@Column
        }
        Label("1. 打开授权页并登录 ChatGPT", 10.5f, V2Colors.ink(.45f))
        if (session.url.isNotBlank()) {
            Spacer(Modifier.height(8.dp))
            AuthLinkButton("打开授权页", session.url, onOpenUrl)
        }
        if (session.code.isNotBlank()) {
            Spacer(Modifier.height(10.dp))
            Label("2. 输入设备码（15 分钟内有效）", 10.5f, V2Colors.ink(.45f))
            Spacer(Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Label(
                    session.code,
                    22f,
                    V2Colors.ink(.90f),
                    FontWeight.SemiBold,
                    modifier = Modifier.weight(1f),
                )
                Box(
                    Modifier
                        .clip(RoundedCornerShape(10.dp))
                        .background(V2Colors.ink(.06f))
                        .clickable {
                            clipboard.setText(AnnotatedString(session.code))
                            copied = true
                        }
                        .padding(horizontal = 10.dp, vertical = 6.dp),
                ) {
                    Label(if (copied) "已复制" else "复制", 10.5f, V2Colors.ink(.55f))
                }
            }
        }
        Spacer(Modifier.height(10.dp))
        Label("授权完成后这里会自动更新，无需手动刷新", 9.5f, V2Colors.ink(.34f))
    }
}

// ---------------------------------------------------------------- Claude Code

@Composable
private fun ClaudeAccountHeader(
    account: ClaudeAccountStatus?,
    login: ClaudeLoginSession?,
    loading: Boolean,
) {
    val loggedIn = account?.loggedIn == true
    val subtitle = when {
        loggedIn -> "已连接 · 电脑上的 Claude Code 会使用这份订阅"
        login?.isPending == true -> "等待浏览器授权…"
        loading -> "读取账号状态…"
        account == null -> "账号状态暂不可用"
        else -> "未登录 · 登录后使用 Claude 订阅额度"
    }
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Outlined.WorkspacePremium,
            contentDescription = null,
            tint = V2Colors.ink(.55f),
            modifier = Modifier.size(17.dp),
        )
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Label("Claude Code", 13.5f, V2Colors.ink(.90f))
            Spacer(Modifier.height(2.dp))
            Label(subtitle, 10f, V2Colors.ink(.36f), maxLines = 2)
        }
        if (loggedIn) {
            Box(
                Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(V2Colors.accent.copy(alpha = .12f))
                    .padding(horizontal = 7.dp, vertical = 3.dp),
            ) {
                Label("订阅", 9.5f, V2Colors.accent, FontWeight.SemiBold)
            }
        }
    }
}

@Composable
private fun ClaudeLoginPanel(
    session: ClaudeLoginSession,
    loading: Boolean,
    onOpenUrl: (String) -> Unit,
    onSubmitCode: (loginId: String, code: String, onResult: (String?) -> Unit) -> Unit,
) {
    var code by remember(session.loginId) { mutableStateOf("") }
    var submitError by remember(session.loginId) { mutableStateOf<String?>(null) }
    var submitting by remember(session.loginId) { mutableStateOf(false) }

    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp)) {
        if (session.status == "failed") {
            Label("登录失败", 11f, V2Colors.rose, FontWeight.Medium)
            Spacer(Modifier.height(4.dp))
            Label(
                session.message.ifBlank { "claude setup-token 已退出" },
                9.5f,
                V2Colors.ink(.38f),
            )
            return@Column
        }
        Label("1. 打开授权页并登录 Claude", 10.5f, V2Colors.ink(.45f))
        if (session.url.isNotBlank()) {
            Spacer(Modifier.height(8.dp))
            AuthLinkButton("打开授权页", session.url, onOpenUrl)
        } else if (session.message.isNotBlank()) {
            Spacer(Modifier.height(4.dp))
            Label(session.message, 9.5f, V2Colors.ink(.38f))
        }
        if (session.needsCode) {
            Spacer(Modifier.height(12.dp))
            Label("2. 把页面上显示的授权码粘回这里", 10.5f, V2Colors.ink(.45f))
            Spacer(Modifier.height(6.dp))
            Box(
                Modifier
                    .fillMaxWidth()
                    .height(44.dp)
                    .clip(RoundedCornerShape(12.dp))
                    .background(V2Colors.surface(.72f))
                    .border(1.dp, V2Colors.line, RoundedCornerShape(12.dp))
                    .padding(horizontal = 12.dp),
                contentAlignment = Alignment.CenterStart,
            ) {
                if (code.isEmpty()) {
                    Label("粘贴授权码（形如 code#state）", 11f, V2Colors.ink(.30f), mono = false)
                }
                BasicTextField(
                    value = code,
                    onValueChange = {
                        code = it
                        submitError = null
                    },
                    singleLine = true,
                    textStyle = TextStyle(fontSize = 11.5.sp, color = V2Colors.ink(.86f)),
                    cursorBrush = SolidColor(V2Colors.accent),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            Spacer(Modifier.height(8.dp))
            PrimaryButton(
                text = when {
                    submitting || loading -> "正在提交…"
                    else -> "提交授权码"
                },
                enabled = code.isNotBlank() && !submitting && !loading,
                modifier = Modifier.fillMaxWidth(),
                onClick = {
                    submitting = true
                    submitError = null
                    onSubmitCode(session.loginId, code.trim()) { error ->
                        submitting = false
                        submitError = error
                    }
                },
            )
        }
        submitError?.let { message ->
            Spacer(Modifier.height(8.dp))
            Label(message, 8.5f, V2Colors.rose700)
        }
        Spacer(Modifier.height(10.dp))
        Label("授权完成后这里会自动更新，无需手动刷新", 9.5f, V2Colors.ink(.34f))
    }
}

@Composable
private fun AuthLinkButton(text: String, url: String, onOpenUrl: (String) -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(V2Colors.accent.copy(alpha = .10f))
            .clickable { onOpenUrl(url) }
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Outlined.Language,
            contentDescription = null,
            tint = V2Colors.accent,
            modifier = Modifier.size(16.dp),
        )
        Spacer(Modifier.width(8.dp))
        Label(text, 12f, V2Colors.accent, FontWeight.Medium, modifier = Modifier.weight(1f))
        Label("在内置浏览器打开", 9f, V2Colors.ink(.34f))
    }
}

// ---------------------------------------------------------------- Gemini

@Composable
private fun GeminiAccountHeader(
    account: GeminiAccountStatus?,
    login: GeminiLoginSession?,
    loading: Boolean,
) {
    val loggedIn = account?.loggedIn == true
    val subtitle = when {
        loggedIn -> listOfNotNull(
            account?.email?.takeIf { it.isNotBlank() },
            account?.projectId?.takeIf { it.isNotBlank() }?.let { "项目 $it" },
        ).joinToString(" · ").ifBlank { "企业通道已就绪" }
        account?.status == "needs_project" -> "企业账号已授权 · 填写项目后才就绪"
        account?.status == "needs_reauth" -> "企业授权已失效 · 请重新登录"
        login?.isPending == true -> "等待浏览器授权…"
        loading -> "读取账号状态…"
        account == null -> "账号状态暂不可用"
        account?.status == "unavailable" -> "未配置企业 OAuth · 个人用户请用 API Key"
        else -> "未连接 · 个人用户请用 Google AI Studio API Key"
    }
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Outlined.Language,
            contentDescription = null,
            tint = V2Colors.ink(.55f),
            modifier = Modifier.size(17.dp),
        )
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Label("Gemini", 13.5f, V2Colors.ink(.90f))
            Spacer(Modifier.height(2.dp))
            Label(subtitle, 10f, V2Colors.ink(.36f), maxLines = 2)
        }
        if (loggedIn) {
            Box(
                Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(V2Colors.accent.copy(alpha = .12f))
                    .padding(horizontal = 7.dp, vertical = 3.dp),
            ) {
                Label("企业", 9.5f, V2Colors.accent, FontWeight.SemiBold)
            }
        } else if (account?.hasApiKey == true) {
            Box(
                Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(V2Colors.ink(.07f))
                    .padding(horizontal = 7.dp, vertical = 3.dp),
            ) {
                Label("API Key", 9.5f, V2Colors.ink(.42f), FontWeight.SemiBold)
            }
        }
    }
}

/** 个人路径说明：明确 API Key 是官方用法，Antigravity 订阅不能在这里登录。 */
@Composable
private fun GeminiPersonalNote(
    account: GeminiAccountStatus?,
    onOpenUrl: (String) -> Unit,
) {
    val personal = account?.personalPath
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp)) {
        Label(
            personal?.message?.takeIf { it.isNotBlank() }
                ?: "个人 Google AI Free / Pro / Ultra 与 Antigravity 订阅不能在这里登录；" +
                "请使用 Google AI Studio API Key（保存到密钥库）。",
            9.5f,
            V2Colors.ink(.40f),
        )
        if (personal?.docsUrl?.isNotBlank() == true) {
            Spacer(Modifier.height(6.dp))
            Label(
                "查看 Google AI Studio 官方说明 ›",
                9.5f,
                V2Colors.accent,
                modifier = Modifier.clickable { onOpenUrl(personal.docsUrl) },
            )
        }
        val quota = account?.quota
        if (quota != null && !quota.officialQuotaWired) {
            Spacer(Modifier.height(4.dp))
            Label("尚未接入官方额度接口，不显示任何估算数字。", 9f, V2Colors.ink(.30f))
        }
    }
}

@Composable
private fun GeminiProjectPanel(
    account: GeminiAccountStatus,
    saving: Boolean,
    onSave: (projectId: String, location: String, onResult: (String?) -> Unit) -> Unit,
) {
    var projectId by remember(account.email) { mutableStateOf(account.projectId.orEmpty()) }
    var location by remember(account.email) {
        mutableStateOf(account.location?.takeIf { it.isNotBlank() } ?: account.defaultLocation)
    }
    var error by remember(account.email) { mutableStateOf<String?>(null) }

    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp)) {
        Label("填写 Google Cloud 项目（企业通道就绪所必需）", 10.5f, V2Colors.ink(.45f))
        Spacer(Modifier.height(8.dp))
        GeminiField(
            value = projectId,
            placeholder = "项目 ID，例如 my-gemini-project",
            onValueChange = {
                projectId = it
                error = null
            },
        )
        Spacer(Modifier.height(8.dp))
        GeminiField(
            value = location,
            placeholder = "location，例如 global / us-central1",
            onValueChange = {
                location = it
                error = null
            },
        )
        error?.let {
            Spacer(Modifier.height(6.dp))
            Label(it, 8.5f, V2Colors.rose700)
        }
        Spacer(Modifier.height(8.dp))
        PrimaryButton(
            text = if (saving) "正在保存…" else "保存项目配置",
            enabled = projectId.isNotBlank() && !saving,
            modifier = Modifier.fillMaxWidth(),
            onClick = {
                onSave(projectId, location) { failure -> error = failure }
            },
        )
    }
}

@Composable
private fun GeminiField(value: String, placeholder: String, onValueChange: (String) -> Unit) {
    Box(
        Modifier
            .fillMaxWidth()
            .height(44.dp)
            .clip(RoundedCornerShape(12.dp))
            .background(V2Colors.surface(.72f))
            .border(1.dp, V2Colors.line, RoundedCornerShape(12.dp))
            .padding(horizontal = 12.dp),
        contentAlignment = Alignment.CenterStart,
    ) {
        if (value.isEmpty()) {
            Label(placeholder, 11f, V2Colors.ink(.30f), mono = false)
        }
        BasicTextField(
            value = value,
            onValueChange = onValueChange,
            singleLine = true,
            textStyle = TextStyle(fontSize = 11.5.sp, color = V2Colors.ink(.86f)),
            cursorBrush = SolidColor(V2Colors.accent),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

@Composable
private fun GeminiLoginPanel(session: GeminiLoginSession, onOpenUrl: (String) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 14.dp)) {
        if (session.status == "failed") {
            Label("登录失败", 11f, V2Colors.rose, FontWeight.Medium)
            Spacer(Modifier.height(4.dp))
            Label(
                session.message.ifBlank { "企业 Google Cloud 登录未完成，请重试或改用 API Key" },
                9.5f,
                V2Colors.ink(.38f),
            )
            return@Column
        }
        Label("1. 打开授权页并登录企业 Google Cloud 账号", 10.5f, V2Colors.ink(.45f))
        if (session.authorizeUrl.isNotBlank()) {
            Spacer(Modifier.height(8.dp))
            AuthLinkButton("打开企业 Google 授权页", session.authorizeUrl, onOpenUrl)
        }
        Spacer(Modifier.height(10.dp))
        Label(
            "授权完成后浏览器会自动回跳，这里会自动更新；不需要手工复制授权码。",
            9.5f,
            V2Colors.ink(.34f),
        )
    }
}
