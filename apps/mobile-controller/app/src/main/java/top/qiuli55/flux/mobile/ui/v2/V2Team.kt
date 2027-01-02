package top.qiuli55.flux.mobile.ui.v2

import android.widget.Toast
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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Groups
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.data.Agent
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.TeamJob
import top.qiuli55.flux.mobile.data.TeamMember
import top.qiuli55.flux.mobile.data.TeamMessage

/**
 * 团队模式（对话级）：顶栏「更多」里的开关、聊天内协同进度卡片、「我的」里的团队配置。
 *
 * 与 ViewModel 同口径：每次操作都经 FluxEnv 取最新配置构造 api，
 * 不做本地伪造数据；没有协同记录时进度卡片不渲染。
 */
internal suspend fun teamApi(): FluxApi = FluxEnv.api(FluxEnv.configWithFreshToken())

private val TEAM_TERMINAL = setOf("completed", "failed", "cancelled")

/** 顶栏「更多」菜单项：显示并切换当前对话的团队模式。 */
@Composable
internal fun TeamModeMenuItem(conversationId: String, onChanged: (Boolean) -> Unit, onDismiss: () -> Unit = {}) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var enabled by remember { mutableStateOf<Boolean?>(null) }
    var busy by remember { mutableStateOf(false) }
    LaunchedEffect(conversationId) {
        enabled = runCatching { teamApi().getTask(conversationId).teamMode }.getOrDefault(false)
    }
    FluxMenuRow(
        icon = Icons.Outlined.Groups,
        label = "Swarm 团队模式",
        enabled = !busy && enabled != null,
        onClick = {
            val next = !(enabled ?: return@FluxMenuRow)
            scope.launch {
                busy = true
                try {
                    val outcome = teamApi().setTeamMode(conversationId, next)
                    enabled = outcome.teamMode
                    onChanged(outcome.teamMode)
                    onDismiss()
                    Toast.makeText(
                        context,
                        if (outcome.teamMode) "团队模式已开启：这个对话可以启动多个子 Agent 协同" else "团队模式已关闭",
                        Toast.LENGTH_SHORT,
                    ).show()
                } catch (e: Exception) {
                    Toast.makeText(context, "操作失败：${e.message}", Toast.LENGTH_SHORT).show()
                } finally {
                    busy = false
                }
            }
        },
        trailing = {
            Label(
                when (enabled) {
                    null -> "加载中"
                    true -> "已开启"
                    else -> "已关闭"
                },
                11f,
                if (enabled == true) V2Colors.accent else V2Colors.ink(.45f),
                maxLines = 1,
            )
        },
    )
}

/** 聊天内的 Swarm 协同卡片：Members / Board 双视图，仅查看子任务与审批。 */
@Composable
internal fun TeamJobsCard(conversationId: String, modifier: Modifier = Modifier, onStop: () -> Unit = {}) {
    var jobs by remember { mutableStateOf<List<TeamJob>>(emptyList()) }
    var statuses by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var expandedJob by remember { mutableStateOf<String?>(null) }
    var boards by remember { mutableStateOf<Map<String, List<TeamMessage>>>(emptyMap()) }
    LaunchedEffect(conversationId) {
        jobs = emptyList()
        statuses = emptyMap()
        expandedJob = null
        while (true) {
            val delayMs = try {
                val api = teamApi()
                val rows = api.listTeamJobs(conversationId)
                jobs = rows
                val running = rows.filter { it.status == "running" }
                if (running.isNotEmpty()) {
                    val ids = running.flatMap { job -> job.members.map { it.taskId } }.distinct()
                    val next = statuses.toMutableMap()
                    ids.forEach { id ->
                        runCatching { api.getTask(id) }.getOrNull()?.let { next[id] = it.status }
                    }
                    statuses = next
                }
                expandedJob?.let { id ->
                    runCatching { api.listTeamMessages(id) }.getOrNull()?.let { board ->
                        boards = boards + (id to board)
                    }
                }
                if (running.isNotEmpty() || expandedJob != null) 4_000L else 20_000L
            } catch (_: Exception) {
                20_000L
            }
            delay(delayMs)
        }
    }
    if (jobs.isEmpty()) return
    Column(modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        if (jobs.any { it.status == "running" }) {
            Label("停止主任务及所有子 Agent", 11f, V2Colors.rose,
                modifier = Modifier.clickable(onClick = onStop).padding(vertical = 6.dp))
        }
        jobs.forEach { job ->
            TeamJobCard(
                job = job,
                statuses = statuses,
                board = boards[job.id] ?: emptyList(),
                expanded = expandedJob == job.id,
                onToggle = { expandedJob = if (expandedJob == job.id) null else job.id },
            )
        }
    }
}

@Composable
private fun TeamJobCard(
    job: TeamJob,
    statuses: Map<String, String>,
    board: List<TeamMessage>,
    expanded: Boolean,
    onToggle: () -> Unit,
) {
    val running = job.status == "running"
    val doneCount = job.members.count { TEAM_TERMINAL.contains(statuses[it.taskId]) }
    var tab by remember { mutableStateOf("members") }
    var detail by remember(job.id) { mutableStateOf<String?>(null) }
    detail?.let { id -> WorkerActivity(id) { detail = null } }
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(V2Colors.surface)
            .border(1.dp, V2Colors.ink(.10f), RoundedCornerShape(14.dp))
            .padding(horizontal = 12.dp, vertical = 10.dp),
    ) {
        Row(
            Modifier.fillMaxWidth().clickable(onClick = onToggle),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                Modifier
                    .size(7.dp)
                    .background(if (running) V2Colors.accent else V2Colors.ink(.30f), CircleShape),
            )
            Spacer(Modifier.width(7.dp))
            Label("团队协同 · ${job.members.size} 个子 Agent", 12.5f, V2Colors.ink(.88f), FontWeight.Medium)
            Spacer(Modifier.weight(1f))
            Label(
                if (job.status == "cancelled") "已停止" else if (running) "并行运行中" else if (job.status == "completed") "已完成" else "有子任务失败",
                10.5f,
                if (running) V2Colors.accent else V2Colors.ink(.50f),
            )
            Spacer(Modifier.width(5.dp))
            Label(if (expanded) "⌃" else "⌄", 11f, V2Colors.ink(.45f))
        }
        Spacer(Modifier.height(3.dp))
        Label(
            (if (running) "已完成 $doneCount/${job.members.size}" else if (job.status == "cancelled") "已停止后续汇报" else "子任务已结束") +
                (if (job.verify) " · 含验证者" else "") +
                (if (!running && !job.verify) " · 未请求复核" else ""),
            10.5f,
            V2Colors.ink(.45f),
        )
        if (!running && job.verify) {
            Spacer(Modifier.height(4.dp))
            val verdictText = job.verdict?.lineSequence()?.firstOrNull()?.orEmpty().orEmpty()
            Label(
                "复核结论 · ${verdictText.ifBlank { "未得出结论" }}",
                10.5f,
                when {
                    verdictText.isBlank() -> V2Colors.ink(.45f)
                    verdictText.trimStart().startsWith("不通过") -> V2Colors.rose
                    else -> V2Colors.accent
                },
                modifier = Modifier
                    .clip(RoundedCornerShape(6.dp))
                    .background(V2Colors.ink(.04f))
                    .padding(horizontal = 7.dp, vertical = 3.dp),
            )
        }
        Spacer(Modifier.height(6.dp))
        if (expanded) {
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                Label(
                    "成员", 12f,
                    if (tab == "members") V2Colors.accent else V2Colors.ink(.50f),
                    modifier = Modifier.clickable { tab = "members" }.padding(vertical = 4.dp),
                )
                Label(
                    "消息板${if (board.isNotEmpty()) "（${board.size}）" else ""}", 12f,
                    if (tab == "board") V2Colors.accent else V2Colors.ink(.50f),
                    modifier = Modifier.clickable { tab = "board" }.padding(vertical = 4.dp),
                )
            }
            Spacer(Modifier.height(4.dp))
        }
        if (!expanded || tab == "members") {
            job.members.forEach { member ->
                val status = if (running) statuses[member.taskId] else if (job.status == "completed") "completed" else statuses[member.taskId] ?: job.status
                if (status == "waiting_for_user_decision") {
                    androidx.compose.runtime.key(member.taskId) { WorkerApproval(member.taskId, member.title) }
                }
                val (text, color) = when (status) {
                    "completed" -> "完成" to V2Colors.ink(.50f)
                    "failed" -> "失败" to V2Colors.rose
                    "cancelled" -> "已停止" to V2Colors.ink(.45f)
                    "waiting_for_user_decision" -> "待审批" to V2Colors.amber
                    "running" -> "运行中" to V2Colors.accent
                    else -> "排队中" to V2Colors.ink(.40f)
                }
                Row(
                    Modifier.fillMaxWidth().clickable { detail = member.taskId }.padding(vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (status == "running") androidx.compose.material3.CircularProgressIndicator(
                        modifier = Modifier.size(12.dp), color = color, strokeWidth = 1.5.dp,
                    ) else Box(Modifier.size(5.dp).background(color, CircleShape))
                    Spacer(Modifier.width(7.dp))
                    Label(
                        member.label.ifBlank { member.title },
                        11.5f,
                        V2Colors.ink(.75f),
                        maxLines = 1,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                    if (member.model.isNotBlank()) {
                        Spacer(Modifier.width(6.dp))
                        Label(member.model, 10f, V2Colors.ink(.40f), maxLines = 1)
                    }
                    Spacer(Modifier.width(8.dp))
                    Label(text, 10.5f, color, maxLines = 1)
                }
            }
        } else {
            Column(Modifier.heightIn(max = 200.dp).verticalScroll(rememberScrollState())) {
                if (board.isEmpty()) {
                    Label("还没有消息。给 worker 追加指令会显示在这里。", 11f, V2Colors.ink(.45f))
                }
                board.forEach { message ->
                    Column(
                        Modifier
                            .fillMaxWidth()
                            .padding(vertical = 3.dp)
                            .clip(RoundedCornerShape(8.dp))
                            .background(V2Colors.ink(.04f))
                            .padding(horizontal = 8.dp, vertical = 5.dp),
                    ) {
                        Label(
                            (if (message.author == "user") "你" else "协调者") +
                                (if (message.target != "all") " · 定向" else " · 广播"),
                            9.5f,
                            V2Colors.ink(.40f),
                        )
                        Label(message.body, 11.5f, V2Colors.ink(.80f))
                    }
                }
            }
        }
    }
}

/** 「我的 → 团队模式」：可复用的执行配置与独立的运行并发上限。 */
@Composable
internal fun TeamSettingsSheet(onDismiss: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var members by remember { mutableStateOf<List<TeamMember>?>(null) }
    var agents by remember { mutableStateOf<List<Agent>>(emptyList()) }
    var maxParallel by remember { mutableIntStateOf(5) }
    var saving by remember { mutableStateOf(false) }

    LaunchedEffect(Unit) {
        try {
            val api = teamApi()
            agents = api.listAgents()
            val settings = api.getTeamSettings()
            members = settings.members
            maxParallel = settings.maxParallel
        } catch (e: Exception) {
            members = emptyList()
            Toast.makeText(context, "团队配置加载失败：${e.message}", Toast.LENGTH_SHORT).show()
        }
    }

    fun save() {
        val current = members ?: return
        scope.launch {
            saving = true
            try {
                teamApi().updateTeamSettings(current.filter { it.agentId.isNotBlank() }, maxParallel)
                Toast.makeText(context, "团队配置已保存", Toast.LENGTH_SHORT).show()
                onDismiss()
            } catch (e: Exception) {
                Toast.makeText(context, "保存失败：${e.message}", Toast.LENGTH_SHORT).show()
            } finally {
                saving = false
            }
        }
    }

    SheetFrame(onDismiss = onDismiss, maxHeightFraction = .85f) {
        Column(
            Modifier
                .fillMaxWidth()
                .heightIn(max = 520.dp)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp, vertical = 16.dp),
        ) {
            Text("团队模式", style = FluxTheme.type.titleL, color = FluxTheme.colors.ink)
            Spacer(Modifier.height(6.dp))
            Text(
                "在对话加号里开启 Swarm，主对话即可拆分并委派子任务。",
                style = FluxTheme.type.caption,
                color = FluxTheme.colors.secondary,
            )
            Spacer(Modifier.height(18.dp))
            Label("执行配置", 13f, V2Colors.ink(.90f), FontWeight.SemiBold)
            Spacer(Modifier.height(6.dp))
            Text(
                "成员留空时跟随主对话，包括 Flux 内置模型，无需添加 Agent。添加成员后，多个子任务会循环使用这些 Agent、模型和 Key 配置。",
                style = FluxTheme.type.caption,
                color = FluxTheme.colors.secondary,
            )
            Spacer(Modifier.height(12.dp))
            when {
                members == null -> Text("正在加载…", style = FluxTheme.type.caption, color = FluxTheme.colors.secondary)
                agents.isEmpty() -> Text(
                    "当前没有可添加的执行 Agent，可以保持留空并直接保存。",
                    style = FluxTheme.type.caption,
                    color = FluxTheme.colors.secondary,
                )
            }
            members?.forEachIndexed { index, member ->
                TeamMemberEditor(
                    member = member,
                    agents = agents,
                    onChange = { next ->
                        members = members?.mapIndexed { i, m -> if (i == index) next else m }
                    },
                    onDelete = { members = members?.filterIndexed { i, _ -> i != index } },
                )
                Spacer(Modifier.height(10.dp))
            }
            if (agents.isNotEmpty()) {
                Label(
                    "+ 添加成员",
                    12.5f,
                    V2Colors.accent,
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .clickable {
                            members = (members ?: emptyList()) + TeamMember(agentId = agents.first().id)
                        }
                        .padding(vertical = 8.dp),
                )
            }
            Spacer(Modifier.height(18.dp))
            Label("运行限制", 13f, V2Colors.ink(.90f), FontWeight.SemiBold)
            Spacer(Modifier.height(6.dp))
            Text(
                "最大并行只限制同时运行的子任务数，不要求等于成员数。超出名额的子任务会等待空位。",
                style = FluxTheme.type.caption,
                color = FluxTheme.colors.secondary,
            )
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Label("最大并行", 12.5f, V2Colors.ink(.75f))
                Spacer(Modifier.weight(1f))
                Label("−", 18f, V2Colors.ink(.70f), modifier = Modifier.clickable {
                    maxParallel = (maxParallel - 1).coerceAtLeast(1)
                }.padding(horizontal = 14.dp, vertical = 8.dp))
                Label("$maxParallel", 13f, V2Colors.ink(.90f), FontWeight.SemiBold)
                Label("+", 17f, V2Colors.ink(.70f), modifier = Modifier.clickable {
                    maxParallel = (maxParallel + 1).coerceAtMost(15)
                }.padding(horizontal = 14.dp, vertical = 8.dp))
            }
            Spacer(Modifier.height(18.dp))
            Box(
                Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(12.dp))
                    .background(V2Colors.accent.copy(alpha = if (saving || members == null) .35f else 1f))
                    .clickable(enabled = !saving && members != null) { save() }
                    .padding(vertical = 12.dp),
                contentAlignment = Alignment.Center,
            ) {
                Label(
                    if (saving) "保存中…" else "保存团队配置",
                    13f,
                    V2Colors.actionInk,
                    FontWeight.SemiBold,
                )
            }
        }
    }
}

@Composable
private fun TeamMemberEditor(
    member: TeamMember,
    agents: List<Agent>,
    onChange: (TeamMember) -> Unit,
    onDelete: () -> Unit,
) {
    var agentMenuOpen by remember { mutableStateOf(false) }
    var modelMenuOpen by remember { mutableStateOf(false) }
    val agent = agents.firstOrNull { it.id == member.agentId }
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .border(1.dp, V2Colors.ink(.10f), RoundedCornerShape(12.dp))
            .padding(10.dp),
    ) {
        OutlinedTextField(
            value = member.label,
            onValueChange = { onChange(member.copy(label = it)) },
            label = { Text("成员称呼（如：研究员）") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.weight(1f)) {
                Label(
                    agent?.spec?.name ?: "选择 Agent",
                    12f,
                    V2Colors.ink(.85f),
                    maxLines = 1,
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .background(V2Colors.ink(.05f))
                        .clickable { agentMenuOpen = true }
                        .padding(horizontal = 10.dp, vertical = 9.dp),
                )
                FluxPickerMenu(
                    expanded = agentMenuOpen,
                    onDismissRequest = { agentMenuOpen = false },
                    width = 228.dp,
                    testTag = "v2_team_agent_menu",
                ) {
                    agents.forEach { option ->
                        FluxPickerRow(
                            selected = member.agentId == option.id,
                            testTag = "v2_team_agent_${option.id}",
                            onClick = {
                                agentMenuOpen = false
                                onChange(member.copy(agentId = option.id, model = "", keyId = ""))
                            },
                        ) {
                            Label(option.spec?.name ?: option.id, 12.5f, V2Colors.ink(.88f), maxLines = 1)
                        }
                    }
                }
            }
            Spacer(Modifier.width(8.dp))
            Box(Modifier.weight(1f)) {
                Label(
                    member.model.ifBlank { "默认模型" },
                    12f,
                    V2Colors.ink(.85f),
                    maxLines = 1,
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .background(V2Colors.ink(.05f))
                        .clickable { modelMenuOpen = true }
                        .padding(horizontal = 10.dp, vertical = 9.dp),
                )
                FluxPickerMenu(
                    expanded = modelMenuOpen,
                    onDismissRequest = { modelMenuOpen = false },
                    width = 228.dp,
                    testTag = "v2_team_model_menu",
                ) {
                    FluxPickerRow(
                        selected = member.model.isBlank(),
                        testTag = "v2_team_model_default",
                        onClick = {
                            modelMenuOpen = false
                            onChange(member.copy(model = "", keyId = ""))
                        },
                    ) {
                        Label("默认模型", 12.5f, V2Colors.ink(.88f), maxLines = 1)
                    }
                    agent?.spec?.models?.forEach { model ->
                        FluxPickerRow(
                            selected = member.model == model && member.keyId.isBlank(),
                            testTag = "v2_team_model_$model",
                            onClick = {
                                modelMenuOpen = false
                                onChange(member.copy(model = model, keyId = ""))
                            },
                        ) {
                            Label(model, 12.5f, V2Colors.ink(.88f), maxLines = 1)
                        }
                    }
                    agent?.spec?.keyModels?.forEach { option ->
                        FluxPickerRow(
                            selected = member.model == option.model && member.keyId == option.keyId,
                            testTag = "v2_team_model_${option.keyId}_${option.model}",
                            onClick = {
                                modelMenuOpen = false
                                onChange(member.copy(model = option.model, keyId = option.keyId))
                            },
                        ) {
                            Label("${option.model} · ${option.keyName}", 12.5f, V2Colors.ink(.88f), maxLines = 1)
                        }
                    }
                }
            }
        }
        Spacer(Modifier.height(6.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Label(
                if (member.enabled) "已启用" else "已停用",
                11f,
                if (member.enabled) V2Colors.accent else V2Colors.ink(.45f),
                modifier = Modifier.clickable { onChange(member.copy(enabled = !member.enabled)) }
                    .padding(vertical = 6.dp),
            )
            Spacer(Modifier.weight(1f))
            Label(
                "删除",
                11f,
                V2Colors.rose,
                modifier = Modifier.clickable(onClick = onDelete).padding(vertical = 6.dp),
            )
        }
    }
}

@Composable
private fun WorkerActivity(id: String, dismiss: () -> Unit) {
    var items by remember(id) { mutableStateOf<List<top.qiuli55.flux.mobile.data.TaskMessage>>(emptyList()) }
    var error by remember(id) { mutableStateOf(false) }
    LaunchedEffect(id) {
        while (true) {
            runCatching { teamApi().listMessages(id, 100) }.onSuccess { items = it; error = false }
                .onFailure { error = true }
            delay(3000)
        }
    }
    SheetFrame(onDismiss = dismiss, maxHeightFraction = .8f) {
        SheetHeader(title = "子 Agent 动态", subtitle = "只读 · 最近 100 条记录", onClose = dismiss)
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (error) Label("连接中断，正在重试", 12f, V2Colors.rose)
            if (items.isEmpty()) Label("等待执行记录", 12f, V2Colors.ink(.55f))
            items.asReversed().filter { it.kind !in setOf("secure_input", "secure_input_result", "handoff") }.forEach {
                if (it.content.isNotBlank()) {
                    Label("#${it.seq} · ${it.kind}", 10f, V2Colors.ink(.45f))
                    Text(it.content, color = V2Colors.ink(.85f))
                }
            }
        }
    }
}

@Composable
private fun WorkerApproval(id: String, title: String) {
    var card by remember(id) { mutableStateOf<V2ApprovalCard?>(null) }
    var busy by remember(id) { mutableStateOf(false) }
    var error by remember(id) { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    LaunchedEffect(id, busy) {
        if (busy) return@LaunchedEffect
        while (true) {
            val next = try {
                val api = teamApi()
                val current = api.getTask(id).takeIf { it.id == id }?.currentDecisionId()
                if (current == null) null else api.listMessages(id).asReversed()
                    .mapNotNull { parseApprovalCard(it.payload) }
                    .firstOrNull { it.id == current && it.status == "pending" && !it.expired }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                null
            }
            currentCoroutineContext().ensureActive()
            if (!busy) card = next
            delay(3000)
        }
    }
    fun decide(key: String, allow: Boolean) {
        if (busy || key != card?.id) return
        busy = true
        card = null
        error = ""
        scope.launch {
            try {
                teamApi().chooseDecision(id, key, if (allow) "choose" else "reject", if (allow) "允许" else null, null)
                card = null
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                error = e.message ?: "审批失败"
            } finally { busy = false }
        }
    }
    card?.let { ApprovalCardMessage(it, title, { key -> decide(key, true) }, { key -> decide(key, false) }) }
    if (error.isNotBlank()) Label(error, 11f, V2Colors.rose)
}
