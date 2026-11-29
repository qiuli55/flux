package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Close
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.data.ApiKeyEntry
import top.qiuli55.flux.mobile.data.KeyProbeModel
import top.qiuli55.flux.mobile.data.KeyProbeResult

/** 新建/修改密钥的请求草稿；keyId 为空表示新建。 */
data class V2KeyDraft(
    val keyId: String?,
    val name: String,
    val provider: String,
    val baseUrl: String,
    val apiKey: String,
    val models: List<String>,
    val wireApi: String,
    val enabled: Boolean,
)

private data class V2KeyProvider(val value: String, val label: String)

private val keyProviders = listOf(
    V2KeyProvider("deepseek", "DeepSeek"),
    V2KeyProvider("openai", "OpenAI"),
    V2KeyProvider("openai_compatible", "兼容"),
    V2KeyProvider("anthropic", "Claude"),
)

@Composable
fun KeyVaultSheet(
    keys: List<ApiKeyEntry>,
    loading: Boolean,
    onRefresh: () -> Unit,
    onSave: (
        V2KeyDraft,
        (error: String, saved: ApiKeyEntry?, probe: KeyProbeResult?) -> Unit,
    ) -> Unit,
    onToggle: (ApiKeyEntry, Boolean, (String) -> Unit) -> Unit,
    onDelete: (ApiKeyEntry, (String) -> Unit) -> Unit,
    onCancelSave: () -> Unit,
    onDismiss: () -> Unit,
) {
    var formOpen by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<ApiKeyEntry?>(null) }
    var name by remember { mutableStateOf("") }
    var provider by remember { mutableStateOf("deepseek") }
    var baseUrl by remember { mutableStateOf("") }
    var apiKey by remember { mutableStateOf("") }
    var modelsText by remember { mutableStateOf("") }
    var wireApi by remember { mutableStateOf("") }
    var enabled by remember { mutableStateOf(true) }
    var saving by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var deleteTarget by remember { mutableStateOf<ApiKeyEntry?>(null) }
    var probeResult by remember { mutableStateOf<KeyProbeResult?>(null) }
    var probeError by remember { mutableStateOf("") }
    var focusField by remember { mutableStateOf("") }
    var focusTick by remember { mutableStateOf(0) }
    val nameFocus = remember { FocusRequester() }
    val apiKeyFocus = remember { FocusRequester() }
    val modelsFocus = remember { FocusRequester() }
    val baseUrlFocus = remember { FocusRequester() }

    LaunchedEffect(focusTick) {
        if (focusTick == 0) return@LaunchedEffect
        when (focusField) {
            "invalid_key" -> apiKeyFocus.requestFocus()
            "model_unavailable" -> modelsFocus.requestFocus()
            "network_unreachable" -> baseUrlFocus.requestFocus()
            // 额度 / 其他失败没有单一字段可改，也把焦点送回表单，避免按钮看起来没反应。
            else -> nameFocus.requestFocus()
        }
    }

    fun requestField(reasonCode: String) {
        focusField = reasonCode
        focusTick += 1
    }

    fun startForm(entry: ApiKeyEntry?) {
        // 切到新建 / 另一条编辑：作废仍在途的保存与探测，旧回调不得写进这张表单。
        onCancelSave()
        editing = entry
        formOpen = true
        name = entry?.name.orEmpty()
        provider = entry?.provider?.takeIf { it.isNotBlank() } ?: "deepseek"
        baseUrl = entry?.baseUrl.orEmpty()
        apiKey = ""
        modelsText = entry?.models?.joinToString("\n").orEmpty()
        wireApi = entry?.wireApi.orEmpty()
        enabled = entry?.enabled ?: true
        error = ""
        notice = ""
        deleteTarget = null
        saving = false
        probeResult = null
        probeError = ""
    }

    fun dismiss() {
        onCancelSave()
        onDismiss()
    }

    SheetFrame(onDismiss = ::dismiss, maxHeightFraction = .93f) {
        Column(
            Modifier
                .weight(1f)
                .fillMaxWidth()
                .imePadding()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp)
                .padding(bottom = 24.dp),
        ) {
            Row(Modifier.fillMaxWidth().padding(top = 2.dp), verticalAlignment = Alignment.Top) {
                Column(Modifier.weight(1f)) {
                    Label("模型与密钥", 21f, V2Colors.ink(.95f), FontWeight.Bold)
                    Spacer(Modifier.height(4.dp))
                    Label(
                        "加密保存，只显示末 4 位；保存时会用该 key 的模型请求一次端点校验可用性",
                        12.5f,
                        V2Colors.ink(.40f),
                    )
                }
                Spacer(Modifier.width(12.dp))
                RoundIconButton(
                    icon = Icons.Outlined.Close,
                    onClick = ::dismiss,
                    size = 30.dp,
                    iconSize = 14.dp,
                    background = V2Colors.ink(.05f),
                    tint = V2Colors.ink(.55f),
                    contentDescription = "关闭",
                )
            }
            Spacer(Modifier.height(12.dp))

            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Label(if (loading) "读取中…" else "共 ${keys.size} 条", 11.5f, V2Colors.ink(.40f))
                Spacer(Modifier.weight(1f))
                SmallPill("刷新", onClick = onRefresh)
                Spacer(Modifier.width(8.dp))
                SmallPill("添加密钥", primary = true) { startForm(null) }
            }

            if (notice.isNotBlank()) {
                Spacer(Modifier.height(10.dp))
                Label(notice, 11.5f, V2Colors.emerald, maxLines = 2)
            }

            if (!formOpen && keys.isEmpty() && !loading) {
                Spacer(Modifier.height(12.dp))
                WhiteCard(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Label("还没有密钥", 15f, V2Colors.ink(.90f), FontWeight.Medium)
                        Label(
                            "添加一条 DeepSeek / OpenAI / 兼容端点 / Claude 的 key 后，登记模型会出现在对应 Agent 的模型下拉里。",
                            11.5f,
                            V2Colors.ink(.40f),
                        )
                    }
                }
            }

            if (keys.isNotEmpty()) {
                Spacer(Modifier.height(12.dp))
                WhiteCard(Modifier.fillMaxWidth()) {
                    Column {
                        keys.forEachIndexed { index, entry ->
                            Column(Modifier.fillMaxWidth()) {
                                Row(
                                    Modifier
                                        .fillMaxWidth()
                                        .clickable { startForm(entry) }
                                        .padding(horizontal = 16.dp, vertical = 14.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Column(Modifier.weight(1f)) {
                                        Row(verticalAlignment = Alignment.CenterVertically) {
                                            Label(entry.name, 15f, V2Colors.ink(.92f), FontWeight.Medium, maxLines = 1)
                                            if (!entry.enabled) {
                                                Spacer(Modifier.width(6.dp))
                                                KeyPill("停用", V2Colors.ink(.42f))
                                            }
                                            if (entry.hasUnreachable) {
                                                Spacer(Modifier.width(6.dp))
                                                KeyPill("有模型不通", V2Colors.rose)
                                            }
                                        }
                                        Spacer(Modifier.height(3.dp))
                                        Label(
                                            "${entry.providerTitle} · ${entry.baseUrl.ifBlank { "默认地址" }} · ${entry.keyHint}",
                                            11.5f,
                                            V2Colors.ink(.40f),
                                            maxLines = 1,
                                        )
                                        if (entry.models.isNotEmpty()) {
                                            Spacer(Modifier.height(2.dp))
                                            Label(
                                                entry.models.joinToString(" / ") { model ->
                                                    val status = entry.connectivityFor(model)
                                                    if (status?.unreachable == true) "$model（不通）" else model
                                                },
                                                11.5f,
                                                V2Colors.ink(.52f),
                                                maxLines = 2,
                                                mono = true,
                                            )
                                        }
                                    }
                                    Spacer(Modifier.width(12.dp))
                                    LightSwitch(entry.enabled, onChange = { value ->
                                        onToggle(entry, value) { err ->
                                            if (err.isNotBlank()) notice = err
                                        }
                                    })
                                }
                                if (index != keys.lastIndex) {
                                    Box(
                                        Modifier
                                            .fillMaxWidth()
                                            .padding(start = 16.dp)
                                            .height(1.dp)
                                            .background(V2Colors.ink(.06f)),
                                    )
                                }
                            }
                        }
                    }
                }
            }

            deleteTarget?.let { entry ->
                Spacer(Modifier.height(12.dp))
                WhiteCard(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Label("删除「${entry.name}」？", 15f, V2Colors.rose, FontWeight.Medium)
                        Label("引用它的任务会回到 Agent 默认模型，此操作不可撤销。", 11.5f, V2Colors.ink(.45f))
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            SmallPill("取消") { deleteTarget = null }
                            SmallPill("确认删除", danger = true) {
                                val target = deleteTarget
                                if (target != null) {
                                    onDelete(target) { err ->
                                        if (err.isBlank()) {
                                            deleteTarget = null
                                            notice = "已删除 ${target.name}"
                                        } else {
                                            notice = err
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            if (formOpen) {
                Spacer(Modifier.height(12.dp))
                WhiteCard(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        Label(if (editing != null) "编辑密钥" else "添加密钥", 15f, V2Colors.ink(.92f), FontWeight.SemiBold)

                        KeyField(
                            "名称",
                            name,
                            { name = it },
                            "DeepSeek 官方",
                            focusRequester = nameFocus,
                        )
                        Column {
                            Label("供应商", 11f, V2Colors.ink(.45f))
                            Spacer(Modifier.height(6.dp))
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                keyProviders.forEach { item ->
                                    val active = provider == item.value
                                    Box(
                                        Modifier
                                            .weight(1f)
                                            .height(32.dp)
                                            .background(
                                                if (active) V2Colors.ink(.08f) else V2Colors.ink(.03f),
                                                RoundedCornerShape(10.dp),
                                            )
                                            .border(
                                                1.dp,
                                                if (active) V2Colors.ink(.20f) else V2Colors.ink(.06f),
                                                RoundedCornerShape(10.dp),
                                            )
                                            .clickable {
                                                provider = item.value
                                                if (item.value != "openai_compatible") wireApi = ""
                                            },
                                        contentAlignment = Alignment.Center,
                                    ) {
                                        Label(item.label, 11f, if (active) V2Colors.ink(.88f) else V2Colors.ink(.48f))
                                    }
                                }
                            }
                        }

                        KeyField(
                            "Base URL",
                            baseUrl,
                            { baseUrl = it },
                            if (provider == "openai_compatible") "必填，例如 https://api.siliconflow.cn/v1" else "留空使用供应商默认地址",
                            focusRequester = baseUrlFocus,
                        )
                        KeyField(
                            "API Key",
                            apiKey,
                            { apiKey = it },
                            if (editing != null) "留空保持原 key" else "sk-...",
                            password = true,
                            focusRequester = apiKeyFocus,
                        )
                        KeyField(
                            "模型（每行一个）",
                            modelsText,
                            { modelsText = it },
                            "deepseek-v4-pro\ndeepseek-flash",
                            singleLine = false,
                            focusRequester = modelsFocus,
                        )

                        if (provider == "openai_compatible") {
                            Column {
                                Label("wire_api", 11f, V2Colors.ink(.45f))
                                Spacer(Modifier.height(6.dp))
                                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    listOf("" to "自动", "chat" to "chat", "responses" to "responses").forEach { (value, text) ->
                                        val active = wireApi == value
                                        SmallPill(text, active = active) { wireApi = value }
                                    }
                                }
                            }
                        }

                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Label("启用", 13f, V2Colors.ink(.70f))
                            Spacer(Modifier.width(8.dp))
                            LightSwitch(enabled, onChange = { enabled = it })
                        }

                        if (saving) {
                            Label("正在保存并逐个模型检查连通性…", 11f, V2Colors.ink(.45f), maxLines = 2)
                        }
                        if (probeError.isNotBlank()) {
                            Label(probeError, 11f, V2Colors.amber700, maxLines = 2)
                        }
                        probeResult?.let { result ->
                            KeyProbeResultBlock(result, onEdit = ::requestField)
                        }
                        if (error.isNotBlank()) {
                            Label(error, 11f, V2Colors.rose, maxLines = 3)
                        }

                        Row(verticalAlignment = Alignment.CenterVertically) {
                            if (editing != null) {
                                SmallPill("删除", danger = true) {
                                    onCancelSave()
                                    deleteTarget = keys.firstOrNull { it.id == editing?.id }
                                    formOpen = false
                                    editing = null
                                    saving = false
                                    probeResult = null
                                    probeError = ""
                                }
                            }
                            Spacer(Modifier.weight(1f))
                            SmallPill("取消") {
                                onCancelSave()
                                formOpen = false
                                editing = null
                                saving = false
                                error = ""
                                probeResult = null
                                probeError = ""
                            }
                            Spacer(Modifier.width(8.dp))
                            SmallPill(
                                if (editing != null) "保存并检查" else "创建并检查",
                                primary = true,
                                enabled = !saving,
                            ) {
                                val cleanName = name.trim()
                                val models = modelsText
                                    .split('\n', ',', '，')
                                    .map { it.trim() }
                                    .filter { it.isNotBlank() }
                                    .distinct()
                                when {
                                    cleanName.isBlank() -> error = "请填写密钥名称"
                                    models.isEmpty() -> error = "至少填写一个模型 id"
                                    editing == null && apiKey.isBlank() -> error = "请填写 API Key"
                                    else -> {
                                        error = ""
                                        probeResult = null
                                        probeError = ""
                                        saving = true
                                        onSave(
                                            V2KeyDraft(
                                                keyId = editing?.id,
                                                name = cleanName,
                                                provider = provider,
                                                baseUrl = baseUrl.trim(),
                                                apiKey = apiKey,
                                                models = models,
                                                wireApi = if (provider == "openai_compatible") wireApi else "",
                                                enabled = enabled,
                                            ),
                                        ) { err, saved, probe ->
                                            saving = false
                                            if (err.isBlank()) {
                                                // 保持表单打开：下面按模型列结果，失败行可直接去修改。
                                                editing = saved ?: editing
                                                apiKey = ""
                                                notice = ""
                                                probeResult = probe
                                                probeError = if (probe == null) {
                                                    "已保存，但未能完成连通性检查；配置已保留，可再点一次保存并检查。"
                                                } else {
                                                    ""
                                                }
                                            } else {
                                                error = err
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

/** 探测结果汇总句；主展示仍是逐模型列表。 */
internal fun keyProbeSummary(result: KeyProbeResult): String {
    val failed = result.models.count { !it.ok }
    return when {
        result.skipped -> result.error.ifBlank { "未发起连通性检查" }
        result.models.isEmpty() -> result.error.ifBlank { "没有可检查的模型" }
        failed == 0 -> "全部 ${result.models.size} 个模型连通正常"
        else -> "${result.models.size} 个模型中 $failed 个不通"
    }
}

/** 单行结果副文案：可用显示耗时，不通显示原因（缺失时兜底）。 */
internal fun keyProbeReasonText(item: KeyProbeModel): String =
    if (item.ok) "${item.latencyMs} ms" else item.reason.ifBlank { "其他失败" }

/** 保存后按模型展示结果；失败行可把焦点送回现有表单字段。 */
@Composable
private fun KeyProbeResultBlock(result: KeyProbeResult, onEdit: (String) -> Unit) {
    val failed = result.models.count { !it.ok }
    val summary = keyProbeSummary(result)
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Label("连通性检查", 12f, V2Colors.ink(.78f), FontWeight.Medium)
            Spacer(Modifier.weight(1f))
            Label(
                summary,
                10.5f,
                if (failed > 0) V2Colors.rose else V2Colors.ink(.45f),
                maxLines = 2,
            )
        }
        result.models.forEach { item ->
            Row(
                Modifier
                    .fillMaxWidth()
                    .background(V2Colors.ink(.03f), RoundedCornerShape(10.dp))
                    .padding(horizontal = 10.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Label(
                        item.model.ifBlank { "（空模型名）" },
                        12f,
                        V2Colors.ink(.78f),
                        mono = true,
                        maxLines = 1,
                    )
                    Label(
                        keyProbeReasonText(item),
                        10.5f,
                        if (item.ok) V2Colors.ink(.45f) else V2Colors.rose,
                        maxLines = 2,
                    )
                }
                KeyPill(
                    if (item.ok) "可用" else "不通",
                    if (item.ok) V2Colors.emerald else V2Colors.rose,
                )
                if (!item.ok) {
                    Spacer(Modifier.width(6.dp))
                    SmallPill("去修改") { onEdit(item.reasonCode) }
                }
            }
        }
    }
}

@Composable
private fun KeyField(
    label: String,
    value: String,
    onChange: (String) -> Unit,
    placeholder: String,
    password: Boolean = false,
    singleLine: Boolean = true,
    focusRequester: FocusRequester? = null,
) {
    Column {
        Label(label, 11f, V2Colors.ink(.45f))
        Spacer(Modifier.height(6.dp))
        Box(
            Modifier
                .fillMaxWidth()
                .heightIn(min = if (singleLine) 44.dp else 88.dp)
                .background(V2Colors.ink(.04f), RoundedCornerShape(12.dp))
                .border(1.dp, V2Colors.ink(.06f), RoundedCornerShape(12.dp))
                .padding(horizontal = 12.dp, vertical = 12.dp),
            contentAlignment = if (singleLine) Alignment.CenterStart else Alignment.TopStart,
        ) {
            if (value.isEmpty()) {
                Label(placeholder, 13f, V2Colors.ink(.28f))
            }
            BasicTextField(
                value = value,
                onValueChange = onChange,
                singleLine = singleLine,
                textStyle = TextStyle(
                    color = V2Colors.ink(.90f),
                    fontSize = 13.sp,
                    fontFamily = FontFamily.Monospace,
                ),
                cursorBrush = SolidColor(V2Colors.accent),
                visualTransformation = if (password) {
                    PasswordVisualTransformation()
                } else {
                    VisualTransformation.None
                },
                modifier = if (focusRequester != null) {
                    Modifier.fillMaxWidth().focusRequester(focusRequester)
                } else {
                    Modifier.fillMaxWidth()
                },
            )
        }
    }
}

@Composable
private fun SmallPill(
    text: String,
    primary: Boolean = false,
    danger: Boolean = false,
    active: Boolean = false,
    enabled: Boolean = true,
    onClick: () -> Unit,
) {
    val background = when {
        !enabled -> V2Colors.ink(.04f)
        primary -> V2Colors.accent
        active -> V2Colors.ink(.08f)
        danger -> V2Colors.rose.copy(alpha = .10f)
        else -> V2Colors.ink(.05f)
    }
    val color = when {
        !enabled -> V2Colors.ink(.28f)
        primary -> V2Colors.actionInk
        danger -> V2Colors.rose
        else -> V2Colors.ink(.62f)
    }
    Box(
        Modifier
            .height(32.dp)
            .background(background, RoundedCornerShape(10.dp))
            .border(
                1.dp,
                if (active) V2Colors.ink(.18f) else Color.Transparent,
                RoundedCornerShape(10.dp),
            )
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 12.dp),
        contentAlignment = Alignment.Center,
    ) {
        Label(text, 11.5f, color, if (primary) FontWeight.SemiBold else FontWeight.Normal, maxLines = 1)
    }
}

@Composable
private fun KeyPill(text: String, tint: Color) {
    Box(
        Modifier
            .background(tint.copy(alpha = .10f), RoundedCornerShape(6.dp))
            .padding(horizontal = 6.dp, vertical = 2.dp),
    ) {
        Label(text, 10f, tint, maxLines = 1)
    }
}
