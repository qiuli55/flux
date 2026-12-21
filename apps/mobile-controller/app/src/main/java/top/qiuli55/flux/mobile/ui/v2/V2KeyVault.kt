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
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.CloudApi
import top.qiuli55.flux.mobile.data.ModelProfile
import top.qiuli55.flux.mobile.data.ModelInfo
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
    val profiles: Map<String, ModelProfile> = emptyMap(),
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
    val modelScope = rememberCoroutineScope()
    var models by remember { mutableStateOf(listOf<String>()) }
    var newModel by remember { mutableStateOf("") }
    var catalog by remember { mutableStateOf(mapOf<String, ModelInfo>()) }
    var profiles by remember { mutableStateOf(mapOf<String, ModelProfile>()) }
    var limits by remember { mutableStateOf(mapOf<String, String>()) }
    var fetching by remember { mutableStateOf(false) }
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
        models = entry?.models.orEmpty()
        newModel = ""
        profiles = entry?.profiles.orEmpty()
        catalog = entry?.catalog.orEmpty()
        limits = profiles.mapValues { it.value.contextTokens?.toString().orEmpty() }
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
        if (newModel.isNotBlank()) {
            models = (models + newModel.trim()).distinct()
            newModel = ""
        }
        val configured = models.associateWith { id ->
            val raw = limits[id].orEmpty().trim()
            val number = parseContextTokens(raw)
            if (raw.isNotBlank() && number == null) {
                error = "$id 上下文应填写正整数或 256K、1M 等形式"
                return
            }
            val max = catalog[id]?.maxTokens
            if (number != null && max != null && number > max) {
                error = "$id 的上限是 $max Token，当前填写 $number"
                return
            }
            (profiles[id] ?: ModelProfile()).copy(contextTokens = number)
        }
        error = when {
            name.isBlank() -> "请填写名称。"
            editing == null && apiKey.isBlank() -> "请填写 API 密钥。"
            models.isEmpty() -> "至少填写一个模型 ID。"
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
                profiles = configured,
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
                PersonalGatewayCard()
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Label(
                        if (loading) "我的密钥 · 读取中…" else "我的密钥 · ${keys.size} 条",
                        12.5f,
                        V2Colors.ink(.62f),
                        FontWeight.Medium,
                    )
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
                                            Row(
                                                Modifier.fillMaxWidth(),
                                                verticalAlignment = Alignment.CenterVertically,
                                            ) {
                                                Label(
                                                    entry.name,
                                                    15f,
                                                    V2Colors.ink(.92f),
                                                    FontWeight.Medium,
                                                    modifier = Modifier.weight(1f, fill = false),
                                                    maxLines = 1,
                                                )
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
                                                V2Colors.ink(.50f),
                                                maxLines = 1,
                                            )
                                            if (entry.models.isNotEmpty()) {
                                                Spacer(Modifier.height(2.dp))
                                                Label(
                                                    entry.models.joinToString(" / "),
                                                    11.5f,
                                                    V2Colors.ink(.58f),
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
                    val savedKey = editing
                    if (savedKey != null && savedKey.baseUrl == baseUrl && savedKey.provider == provider &&
                        savedKey.anthropicBaseUrl == anthropicBaseUrl && apiKey.isBlank()) {
                        SmallPill(if (fetching) "正在读取…" else "读取供应商模型与能力", enabled = !fetching && !saving) {
                            fetching = true
                            error = ""
                            modelScope.launch {
                                try {
                                    val data = FluxEnv.api(FluxEnv.configWithFreshToken()).catalog(savedKey.id)
                                    if (editing?.id == savedKey.id) catalog = data
                                } catch (e: Exception) {
                                    error = e.message ?: "无法读取模型目录，请检查端点和密钥"
                                } finally { fetching = false }
                            }
                        }
                    } else {
                        Label("保存连接后可读取模型目录。未提供的能力标为未知。", 11f, V2Colors.ink(.6f))
                    }
                    KeyField("添加模型", newModel, { newModel = it }, "模型 ID 或搜索目录", enabled = !saving)
                    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        val term = newModel.trim()
                        if (term.isNotEmpty()) SmallPill("＋ 添加", enabled = !saving) {
                            models = (models + term).distinct()
                            newModel = ""
                        }
                        catalog.keys.filter { it !in models && it.contains(term, true) }.take(12).forEach { id ->
                            SmallPill("＋ $id", enabled = !saving) { models = models + id; newModel = "" }
                        }
                    }
                    models.forEach { id ->
                        val profile = profiles[id] ?: ModelProfile()
                        val info = catalog[id]
                        Column(Modifier.fillMaxWidth().background(V2Colors.bg, RoundedCornerShape(14.dp)).padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Label(id, 14f, V2Colors.ink, modifier = Modifier.weight(1f))
                                SmallPill("移除", danger = true, enabled = !saving) { models = models - id }
                            }
                            Label("上下文上限 · " + (info?.maxTokens?.let { "$it Token" } ?: "未知"),
                                11f, V2Colors.ink(.6f))
                            KeyField("使用上限", limits[id].orEmpty(), { limits = limits + (id to it) },
                                "自动，或输入 256K / 1M", enabled = !saving)
                            val raw = limits[id].orEmpty()
                            val n = parseContextTokens(raw)
                            if (raw.isNotBlank() && (n == null || n > (info?.maxTokens ?: Int.MAX_VALUE))) {
                                Label("$id · 上下文无效或超出模型上限", 12f, V2Colors.accent)
                            }
                            Label("思考模式 · " + when(info?.thinking) {
                                true -> "支持"; false -> "不支持"; null -> "未验证"
                            }, 12f, V2Colors.ink(.72f))
                            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                                mapOf("" to "继承", "none" to "关闭", "low" to "低", "medium" to "中", "high" to "高").forEach { (v,label) ->
                                    val allowed = v.isBlank() || v == "none" || (info?.thinking != false &&
                                        (info?.levels.isNullOrEmpty() || v in info!!.levels))
                                    SmallPill(label, primary = profile.thinking == v, enabled = allowed && !saving) {
                                        profiles = profiles + (id to profile.copy(thinking = v))
                                    }
                                }
                            }
                            Label("输入类型 · " + (info?.inputs?.takeIf { it.isNotEmpty() }?.joinToString(" / ") ?: "未验证"),
                                12f, V2Colors.ink(.72f))
                            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                                mapOf("text" to "文本", "image" to "图片", "audio" to "音频", "video" to "视频", "file" to "文件").forEach { (v,label) ->
                                    val checked = v in profile.inputs
                                    SmallPill(label, primary = checked, enabled = !saving && (checked ||
                                        info?.inputs.isNullOrEmpty() || v in info!!.inputs)) {
                                        profiles = profiles + (id to profile.copy(inputs =
                                            if (checked) profile.inputs - v else profile.inputs + v))
                                    }
                                }
                            }
                            Label("Token 计数 · 自动识别失败时使用估算", 11f, V2Colors.ink(.6f))
                            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                                listOf("auto", "o200k_base", "cl100k_base").forEach { v ->
                                    SmallPill(if (v == "auto") "自动" else v, primary = profile.tokenizer == v, enabled = !saving) {
                                        profiles = profiles + (id to profile.copy(tokenizer = v))
                                    }
                                }
                            }
                        }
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

@Composable
private fun PersonalGatewayCard() {
    val scope = rememberCoroutineScope()
    val uri = androidx.compose.ui.platform.LocalUriHandler.current
    var owner by remember { mutableStateOf("") }
    var bound by remember { mutableStateOf<Boolean?>(null) }
    var editing by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf(false) }
    var secret by remember { mutableStateOf("") }
    var issue by remember { mutableStateOf("") }
    var pending by remember { mutableStateOf(false) }
    fun update(token: String? = null) {
        if (pending) return
        pending = true
        issue = ""
        scope.launch {
            try {
                val session = FluxEnv.currentAccount() ?: return@launch
                val identity = session.cloudUrl + "/" + session.username
                check(owner.isEmpty() || owner == identity)
                owner = identity
                bound = CloudApi(session.cloudUrl).personalBinding(session, token)
                editing = false
                confirm = false
            } catch (cancel: kotlinx.coroutines.CancellationException) {
                throw cancel
            } catch (_: Exception) {
                issue = "未能确认绑定，请检查令牌或刷新状态"
            } finally {
                secret = ""
                pending = false
            }
        }
    }
    LaunchedEffect(Unit) { update() }
    if (owner.isEmpty()) return
    WhiteCard(Modifier.fillMaxWidth()) {
        Column(Modifier.fillMaxWidth().padding(16.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Label(
                    "Flux 内置 · New API",
                    15.5f,
                    V2Colors.ink,
                    FontWeight.SemiBold,
                    modifier = Modifier.weight(1f),
                    maxLines = 1,
                )
                Spacer(Modifier.width(8.dp))
                KeyPill(
                    when (bound) {
                        true -> "已绑定"
                        false -> "未绑定"
                        null -> "读取中"
                    },
                    if (bound == true) V2Colors.emerald else V2Colors.ink(.55f),
                )
            }
            Spacer(Modifier.height(5.dp))
            Label(when (bound) {
                true -> "在支持的 Agent 中选择内置模型，使用个人网关额度"
                false -> "绑定自己的模型令牌，额度由 New API 管理"
                null -> "正在获取绑定状态"
            }, 12f, V2Colors.ink(.62f), maxLines = 2)
            Spacer(Modifier.height(12.dp))
            if (editing) {
                KeyField("New API 令牌 · 加密保存在账号云", secret, { secret = it }, "sk-…",
                    password = true, secret = true, enabled = !pending)
                Spacer(Modifier.height(8.dp))
            }
            if (issue.isNotEmpty()) {
                Label(issue, 12f, V2Colors.accent)
                Spacer(Modifier.height(8.dp))
            }
            if (confirm) {
                Label("解绑后，使用该令牌的任务将无法继续调用模型。", 12f, V2Colors.accent)
                Spacer(Modifier.height(8.dp))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (editing || confirm) {
                    SmallPill("取消", enabled = !pending) { secret = ""; editing = false; confirm = false }
                    SmallPill(if (confirm) "确认解绑" else "验证并保存", primary = true,
                        enabled = !pending && (confirm || secret.isNotBlank())) { update(if (confirm) "" else secret.trim()) }
                } else {
                    SmallPill(if (bound == true) "更换" else "绑定", primary = true, enabled = !pending) { editing = true }
                    if (bound == true) SmallPill("解绑", enabled = !pending) { confirm = true }
                    SmallPill("刷新", enabled = !pending) { update() }
                }
            }
            if (bound == true && !editing && !confirm) {
                Spacer(Modifier.height(12.dp))
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Label(
                        "充值前请确认浏览器登录的是令牌所属账号，入账以网关为准。",
                        11f,
                        V2Colors.ink(.50f),
                        modifier = Modifier.weight(1f),
                        maxLines = 3,
                    )
                    Spacer(Modifier.width(12.dp))
                    SmallPill("New API 充值") {
                        runCatching { uri.openUri("https://api.qiuli55.top/wallet") }.onFailure { issue = "无法打开浏览器" }
                    }
                }
            }
        }
    }
    Spacer(Modifier.height(14.dp))
}

internal fun parseContextTokens(raw: String): Int? {
    val value = raw.trim().uppercase()
    val factor = when { value.endsWith("K") -> 1000; value.endsWith("M") -> 1000000; else -> 1 }
    val count = (if (factor == 1) value else value.dropLast(1)).toIntOrNull() ?: return null
    return if (count in 1..(100000000 / factor)) count * factor else null
}
