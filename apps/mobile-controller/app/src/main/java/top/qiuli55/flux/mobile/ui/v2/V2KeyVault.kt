package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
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
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Close
import androidx.compose.material.icons.outlined.Visibility
import androidx.compose.material.icons.outlined.VisibilityOff
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.data.ApiKeyEntry
import top.qiuli55.flux.mobile.data.ModelProfile
import java.net.URI

/** 新建/修改密钥的请求草稿；keyId 为空表示新建。 */
data class V2KeyDraft(
    val keyId: String?,
    val name: String,
    val provider: String,
    val baseUrl: String,
    val anthropicBaseUrl: String = "",
    val apiKey: String,
    val models: List<String>,
    val modelProfiles: List<ModelProfile> = emptyList(),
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
    onSave: (V2KeyDraft, (error: String, notice: String) -> Unit) -> Unit,
    onToggle: (ApiKeyEntry, Boolean, (String) -> Unit) -> Unit,
    onDelete: (ApiKeyEntry, (String) -> Unit) -> Unit,
    onDismiss: () -> Unit,
) {
    val scroll = rememberScrollState()
    var formOpen by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<ApiKeyEntry?>(null) }
    var name by remember { mutableStateOf("") }
    var provider by remember { mutableStateOf("deepseek") }
    var baseUrl by remember { mutableStateOf("") }
    var anthropicBaseUrl by remember { mutableStateOf("") }
    var apiKey by remember { mutableStateOf("") }
    var profiles by remember { mutableStateOf(listOf(ModelProfile())) }
    var windows by remember { mutableStateOf(listOf("")) }
    var budgets by remember { mutableStateOf(listOf("")) }
    var expandedModel by remember { mutableStateOf(-1) }

    fun setModels(models: List<ModelProfile>) {
        profiles = models
        windows = models.map { it.window?.toString().orEmpty() }
        budgets = models.map { it.budget?.toString().orEmpty() }
    }

    fun editedModels() = profiles.mapIndexed { index, profile ->
        profile.copy(id = profile.id.trim(), displayName = profile.displayName.trim(),
            window = windows[index].toLongOrNull(), budget = budgets[index].toLongOrNull())
    }
    var wireApi by remember { mutableStateOf("") }
    var enabled by remember { mutableStateOf(true) }
    var saving by remember { mutableStateOf(false) }
    var advanced by remember { mutableStateOf(false) }
    var revealKey by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var deleteTarget by remember { mutableStateOf<ApiKeyEntry?>(null) }

    fun startForm(entry: ApiKeyEntry?) {
        editing = entry
        formOpen = true
        name = entry?.name.orEmpty()
        provider = entry?.provider?.takeIf { it.isNotBlank() } ?: "deepseek"
        baseUrl = entry?.baseUrl.orEmpty()
        anthropicBaseUrl = entry?.anthropicBaseUrl.orEmpty()
        apiKey = ""
        setModels(entry?.modelProfiles ?: entry?.models?.map { ModelProfile(id = it) } ?: listOf(ModelProfile()))
        expandedModel = -1
        wireApi = entry?.wireApi.orEmpty()
        enabled = entry?.enabled ?: true
        advanced = baseUrl.isNotBlank() || anthropicBaseUrl.isNotBlank()
        revealKey = false
        error = ""
        notice = ""
        deleteTarget = null
    }

    fun closeForm() {
        formOpen = false
        editing = null
        apiKey = ""
        revealKey = false
        error = ""
    }

    fun saveForm() {
        val edited = editedModels()
        val models = edited.map { it.id }
        val invalid = edited.indices.firstOrNull { index ->
            val profile = edited[index]
            val window = profile.window
            val budget = profile.budget
            (windows[index].isNotBlank() && (window ?: 0) <= 0) ||
                (budgets[index].isNotBlank() && (budget ?: 0) <= 0) ||
                (window != null && budget != null && budget > window)
        }
        error = when {
            name.isBlank() -> "请填写名称。"
            editing == null && apiKey.isBlank() -> "请填写 API 密钥。"
            models.isEmpty() || models.any { it.isBlank() || it.length > 128 } -> "每个模型须填写有效 ID。"
            models.distinct().size != models.size -> "模型 ID 不能重复。"
            invalid != null -> "第 ${invalid + 1} 个模型的窗口或预算无效。"
            provider == "openai_compatible" && baseUrl.isBlank() && anthropicBaseUrl.isBlank() ->
                "OpenAI 格式端点和 AC 格式端点至少填写一个。"
            baseUrl.isNotBlank() && !validKeyEndpoint(baseUrl) ->
                "请填写有效的 HTTP 或 HTTPS OpenAI 格式端点。"
            anthropicBaseUrl.isNotBlank() && !validKeyEndpoint(anthropicBaseUrl) ->
                "请填写有效的 HTTP 或 HTTPS AC 格式端点。"
            else -> ""
        }
        if (error.isNotBlank() || saving) return
        saving = true
        revealKey = false
        onSave(
            V2KeyDraft(
                keyId = editing?.id,
                name = name.trim(),
                provider = provider,
                baseUrl = baseUrl.trim(),
                anthropicBaseUrl = anthropicBaseUrl.trim(),
                apiKey = apiKey.trim(),
                models = models,
                modelProfiles = edited,
                wireApi = if (provider == "openai_compatible") wireApi else "",
                enabled = enabled,
            ),
        ) { failure, confirmation ->
            saving = false
            if (failure.isBlank()) {
                closeForm()
                notice = confirmation.ifBlank { "已保存" }
            } else {
                error = failure
            }
        }
    }

    LaunchedEffect(formOpen) { scroll.scrollTo(0) }
    SheetFrame(onDismiss = onDismiss, maxHeightFraction = .93f) {
        Column(
            Modifier
                .weight(1f)
                .fillMaxWidth()
                .imePadding()
                .verticalScroll(scroll)
                .padding(horizontal = 20.dp)
                .padding(bottom = 24.dp),
        ) {
            Row(Modifier.fillMaxWidth().padding(top = 2.dp), verticalAlignment = Alignment.Top) {
                Column(Modifier.weight(1f)) {
                    val title = when {
                        !formOpen -> "模型与密钥"
                        editing != null -> "编辑密钥"
                        else -> "添加密钥"
                    }
                    Label(title, 21f, V2Colors.ink(.95f), FontWeight.Bold)
                    Spacer(Modifier.height(4.dp))
                    Label("密钥加密保存", 12.5f, V2Colors.ink(.58f))
                }
                Spacer(Modifier.width(12.dp))
                RoundIconButton(
                    icon = if (formOpen) Icons.AutoMirrored.Outlined.ArrowBack else Icons.Outlined.Close,
                    onClick = {
                        if (!saving) {
                            if (formOpen) closeForm() else onDismiss()
                        }
                    },
                    size = 30.dp,
                    iconSize = 14.dp,
                    background = V2Colors.ink(.05f),
                    tint = V2Colors.ink(.55f),
                    contentDescription = if (formOpen) "返回密钥库" else "关闭",
                )
            }
            Spacer(Modifier.height(12.dp))

            if (!formOpen) {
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
                                                if (entry.baseUrl.isNotBlank()) {
                                                    Spacer(Modifier.width(6.dp))
                                                    KeyPill("OpenAI", V2Colors.ink(.55f))
                                                }
                                                if (entry.anthropicBaseUrl.isNotBlank()) {
                                                    Spacer(Modifier.width(6.dp))
                                                    KeyPill("AC", V2Colors.emerald)
                                                }
                                                if (!entry.enabled) {
                                                    Spacer(Modifier.width(6.dp))
                                                    KeyPill("停用", V2Colors.ink(.42f))
                                                }
                                            }
                                            Spacer(Modifier.height(3.dp))
                                            val endpointSummary = listOfNotNull(
                                                entry.baseUrl.takeIf { it.isNotBlank() }?.let { "OpenAI: $it" },
                                                entry.anthropicBaseUrl.takeIf { it.isNotBlank() }?.let { "AC: $it" },
                                            ).joinToString(" · ").ifBlank { "默认地址" }
                                            Label(
                                                "${entry.providerTitle} · $endpointSummary · ${entry.keyHint}",
                                                11.5f,
                                                V2Colors.ink(.40f),
                                                maxLines = 1,
                                            )
                                            if (entry.models.isNotEmpty()) {
                                                Spacer(Modifier.height(2.dp))
                                                Label(
                                                    entry.models.joinToString(" / "),
                                                    11.5f,
                                                    V2Colors.ink(.52f),
                                                    maxLines = 1,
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
            }

            if (formOpen) {
                Column(verticalArrangement = Arrangement.spacedBy(15.dp)) {
                    Column {
                        Label("供应商", 13f, V2Colors.ink(.70f), FontWeight.Medium)
                        Spacer(Modifier.height(7.dp))
                        Row(
                            Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(7.dp),
                        ) {
                            keyProviders.forEach { item ->
                                ModelSourceChip(item.label, provider == item.value) {
                                    if (!saving && provider != item.value) {
                                        provider = item.value
                                        baseUrl = ""
                                        anthropicBaseUrl = ""
                                        wireApi = ""
                                        advanced = false
                                    }
                                }
                            }
                        }
                    }
                    KeyField("名称", name, { name = it }, "例如 个人密钥池", enabled = !saving)
                    KeyField(
                        "API 密钥",
                        apiKey,
                        { apiKey = it },
                        if (editing != null) "留空保留已保存的密钥" else "粘贴供应商提供的密钥",
                        password = !revealKey,
                        secret = true,
                        enabled = !saving,
                        onToggleVisibility = { revealKey = !revealKey },
                    )
                    profiles.forEachIndexed { index, profile ->
                        fun update(value: ModelProfile) {
                            profiles = profiles.mapIndexed { i, old -> if (i == index) value else old }
                        }
                        SmallPill(
                            (profile.displayName.ifBlank { profile.id.ifBlank { "新模型" } }) +
                                if (index == 0) " · 默认" else "",
                            enabled = !saving,
                        ) { expandedModel = if (expandedModel == index) -1 else index }
                        if (expandedModel == index) {
                            KeyField("显示名称", profile.displayName, { update(profile.copy(displayName = it.take(128))) }, "留空使用模型 ID", enabled = !saving)
                            KeyField("模型 ID", profile.id, { update(profile.copy(id = it.take(128))) }, "供应商原始 ID", enabled = !saving)
                            KeyField("上下文窗口（tokens）", windows[index], { value -> windows = windows.mapIndexed { i, old -> if (i == index) value else old } }, "留空自动", enabled = !saving)
                            KeyField("上下文预算（tokens）", budgets[index], { value -> budgets = budgets.mapIndexed { i, old -> if (i == index) value else old } }, "留空自动", enabled = !saving)
                            SmallPill("思考：" + when (profile.reasoningMode) {
                                "supported" -> "支持"
                                "unsupported" -> "不支持"
                                else -> "自动"
                            }, enabled = !saving) {
                                val next = when (profile.reasoningMode) {
                                    "auto" -> "supported"
                                    "supported" -> "unsupported"
                                    else -> "auto"
                                }
                                update(profile.copy(reasoningMode = next, reasoningLevels = null))
                            }
                            if (profile.reasoningMode == "supported") {
                                listOf("none" to "关闭", "low" to "低", "medium" to "中", "high" to "高").forEach { (id, label) ->
                                    val levels = profile.reasoningLevels.orEmpty()
                                    SmallPill("思考档位：$label" + if (id in levels) " ✓" else "", enabled = !saving) {
                                        val updated = if (id in levels) levels - id else levels + id
                                        update(profile.copy(reasoningLevels = updated.ifEmpty { null }))
                                    }
                                }
                            }
                            SmallPill(if (profile.inputModalities == null) "输入能力：自动" else "输入能力：手动", enabled = !saving) {
                                update(profile.copy(inputModalities = if (profile.inputModalities == null) listOf("text") else null))
                            }
                            profile.inputModalities?.let { modes ->
                                listOf("image" to "图片", "audio" to "音频", "video" to "视频", "file" to "文件").forEach { (id, label) ->
                                    SmallPill(label + if (id in modes) " ✓" else "", enabled = !saving) {
                                        update(profile.copy(inputModalities = if (id in modes) modes - id else modes + id))
                                    }
                                }
                            }
                            if (index > 0) SmallPill("上移", enabled = !saving) {
                                profiles = profiles.toMutableList().apply { add(index - 1, removeAt(index)) }
                                windows = windows.toMutableList().apply { add(index - 1, removeAt(index)) }
                                budgets = budgets.toMutableList().apply { add(index - 1, removeAt(index)) }
                                expandedModel = index - 1
                            }
                            SmallPill("删除模型", enabled = !saving) {
                                profiles = profiles.filterIndexed { i, _ -> i != index }
                                windows = windows.filterIndexed { i, _ -> i != index }
                                budgets = budgets.filterIndexed { i, _ -> i != index }
                                expandedModel = -1
                            }
                        }
                    }
                    SmallPill("＋ 添加模型", enabled = !saving && profiles.size < 64) {
                        profiles = profiles + ModelProfile()
                        windows = windows + ""
                        budgets = budgets + ""
                        expandedModel = profiles.lastIndex
                    }
                    if (provider != "openai_compatible") {
                        SmallPill(if (advanced) "收起连接设置" else "连接设置", enabled = !saving) {
                            advanced = !advanced
                        }
                    }
                    if (provider == "openai_compatible" || advanced) {
                        KeyField(
                            "OpenAI 端点",
                            baseUrl,
                            { baseUrl = it },
                            "https://example.com/v1",
                            keyboardType = KeyboardType.Uri,
                            enabled = !saving,
                        )
                        KeyField(
                            "AC 端点",
                            anthropicBaseUrl,
                            { anthropicBaseUrl = it },
                            "https://api.anthropic.com",
                            keyboardType = KeyboardType.Uri,
                            enabled = !saving,
                        )
                    }
                    if (provider == "openai_compatible") {
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Label("接口协议", 13f, V2Colors.ink(.70f), FontWeight.Medium)
                            Row(
                                Modifier.horizontalScroll(rememberScrollState()),
                                horizontalArrangement = Arrangement.spacedBy(7.dp),
                            ) {
                                listOf("" to "自动", "chat" to "Chat", "responses" to "Responses").forEach { (id, label) ->
                                    ModelSourceChip(label, wireApi == id) {
                                        if (!saving) wireApi = id
                                    }
                                }
                            }
                        }
                    }
                    if (editing != null) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Label("启用", 13f, V2Colors.ink(.70f))
                            Spacer(Modifier.width(8.dp))
                            LightSwitch(enabled, onChange = { if (!saving) enabled = it })
                            Spacer(Modifier.weight(1f))
                            SmallPill("删除", danger = true, enabled = !saving) {
                                deleteTarget = keys.firstOrNull { it.id == editing?.id }
                                closeForm()
                            }
                        }
                    }
                }
            }
        }

        if (formOpen) {
            Column(
                Modifier.fillMaxWidth().imePadding().padding(start = 20.dp, end = 20.dp, bottom = 12.dp),
                verticalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                if (error.isNotBlank()) Label(error, 12f, V2Colors.rose)
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    SmallPill("取消", enabled = !saving, onClick = ::closeForm)
                    Spacer(Modifier.width(8.dp))
                    SmallPill(
                        if (saving) "正在校验…" else "保存并校验",
                        primary = true,
                        enabled = !saving,
                        onClick = ::saveForm,
                    )
                }
            }
        }
    }
}

internal fun validKeyEndpoint(value: String): Boolean =
    runCatching {
        val uri = URI(value.trim())
        uri.scheme?.lowercase() in setOf("http", "https") && !uri.host.isNullOrBlank() && uri.userInfo == null
    }.getOrDefault(false)


@Composable
private fun KeyField(
    label: String,
    value: String,
    onChange: (String) -> Unit,
    placeholder: String,
    password: Boolean = false,
    singleLine: Boolean = true,
    secret: Boolean = false,
    keyboardType: KeyboardType = KeyboardType.Text,
    enabled: Boolean = true,
    onToggleVisibility: (() -> Unit)? = null,
) {
    Column {
        Label(label, 13f, V2Colors.ink(.70f), FontWeight.Medium)
        Spacer(Modifier.height(6.dp))
        Row(
            Modifier
                .fillMaxWidth()
                .heightIn(min = if (singleLine) 46.dp else 72.dp)
                .background(V2Colors.bg, RoundedCornerShape(12.dp))
                .border(1.dp, V2Colors.line, RoundedCornerShape(12.dp))
                .padding(horizontal = 12.dp, vertical = 7.dp),
            verticalAlignment = if (singleLine) Alignment.CenterVertically else Alignment.Top,
        ) {
            BasicTextField(
                value = value,
                onValueChange = onChange,
                singleLine = singleLine,
                enabled = enabled,
                keyboardOptions = KeyboardOptions(
                    keyboardType = if (secret) KeyboardType.Password else keyboardType,
                    autoCorrect = !secret && singleLine && keyboardType == KeyboardType.Text,
                ),
                textStyle = TextStyle(
                    color = V2Colors.ink(.90f),
                    fontSize = 14.sp,
                    fontFamily = if (secret || !singleLine) FontFamily.Monospace else FontFamily.Default,
                ),
                cursorBrush = SolidColor(V2Colors.accent),
                visualTransformation = if (password) PasswordVisualTransformation() else VisualTransformation.None,
                modifier = Modifier.weight(1f),
                decorationBox = { field ->
                    Box {
                        if (value.isEmpty()) Label(placeholder, 13f, V2Colors.ink(.51f))
                        field()
                    }
                },
            )
            if (onToggleVisibility != null) {
                Spacer(Modifier.width(6.dp))
                RoundIconButton(
                    if (password) Icons.Outlined.Visibility else Icons.Outlined.VisibilityOff,
                    onClick = onToggleVisibility,
                    size = 32.dp,
                    iconSize = 16.dp,
                    contentDescription = if (password) "显示密钥" else "隐藏密钥",
                )
            }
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
