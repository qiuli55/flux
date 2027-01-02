package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import top.qiuli55.flux.mobile.data.BuiltinPolicy
import top.qiuli55.flux.mobile.data.DesignPreview

// ------------------------------------------------------------------ 模型

data class V2Agent(
    val id: String,
    val name: String,
    val role: String,
    val load: Int,
    val running: Int,
    val tint: Color,
    /** 是否原生逐 token 流式；false 时界面标注「非逐字流式」。 */
    val nativeStreaming: Boolean = true,
    /** 执行该 Agent 的 runtime（dsh / codex / opencode / claude-code），用于匹配运行时图标。 */
    val runtime: String = "",
    val permissionModes: List<String> = emptyList(),
    val sdkReady: Boolean? = null,
)

/** 模型与来源一起标识可选项，防止不同账号的同名模型互相覆盖。 */
data class V2ModelOption(
    val model: String,
    val label: String = model,
    val keyId: String? = null,
    val sourceLabel: String = "默认通道",
    val sourceKind: String = "",
    val builtin: top.qiuli55.flux.mobile.data.BuiltinOffer? = null,
    /** A visible entitlement entry that requires Flux sign-in before it can be selected. */
    val loginRequired: Boolean = false,
)

data class V2DeviceAgent(val agentId: String, val models: List<V2ModelOption>)

data class V2Device(
    val name: String,
    val kind: V2DeviceKind,
    val agents: List<V2DeviceAgent>,
)

enum class V2DeviceKind { LAPTOP, DESKTOP, PHONE }

/** 当前设备上已配置的 Agent + 该 Agent 可用模型。 */
data class V2AgentOption(val agent: V2Agent, val models: List<V2ModelOption>)

enum class V2MessageRole { SYSTEM, USER, AGENT }

/** 历史消息里的一条附件：只用来渲染文件名与大小。 */
data class V2MessageFile(val name: String, val size: Long)

/** 对话里的设计稿卡片：Agent 通过 design.share 写入，点开进入原生画布。 */
data class V2DesignCard(
    val id: String,
    val name: String,
    val project: String = "",
    val description: String = "",
    val version: Int = 0,
    val screenCount: Int = 0,
    val layerCount: Int = 0,
    val updatedAt: String = "",
    val bg: String = "#F4F6F9",
    /** 第一屏的尺寸与节点子集，用于卡片上的小画布预览。 */
    val preview: DesignPreview? = null,
)

/** 对话里的 Artifact 卡片：Agent 通过 artifact.publish 写入，点开进入产物详情。 */
data class V2ArtifactCard(
    val id: String,
    /** page / doc */
    val type: String,
    val title: String,
    val summary: String = "",
    /** 画廊副标题；summary 为空时卡片用它兜底。 */
    val description: String = "",
    val icon: String = "",
    val pinned: Boolean = false,
    val version: Int = 0,
)

/** 计划卡里的一步：标题必填，说明可空。 */
data class V2PlanStep(val title: String, val detail: String? = null)

/**
 * Agent 用 plan.write 产出的实施计划（kind = plan_card）。
 * 计划文档落在 Flux 自有目录，卡片只展示标题、步骤与涉及文件。
 */
data class V2PlanCard(
    val title: String,
    val steps: List<V2PlanStep> = emptyList(),
    val files: List<String> = emptyList(),
    val planPath: String = "",
    val markdown: String? = null,
)

/**
 * 审批卡（kind = decision / decision_result）。
 * kind 为 high_risk_command（正常模式高风险命令）或 protected_access（受保护对象，任何模式都问）。
 */
data class V2ApprovalCard(
    val id: String,
    val kind: String,
    val question: String,
    val detail: String = "",
    val command: String = "",
    val reason: String = "",
    /** pending / resolved / rejected / expired（auto_resolved 也按已决策显示）。 */
    val status: String = "pending",
    val chosen: String? = null,
    val expired: Boolean = false,
)

/**
 * 安全输入卡片（kind = secure_input）：密钥只进本机密钥库，不进对话上下文。
 * 已提交过的卡片按 [stored] 显示「已安全存储」并锁住输入框。
 */
data class V2SecureInputCard(
    val messageId: String,
    val title: String,
    val description: String = "",
    val placeholder: String = "粘贴密钥",
    /** 密钥库里保存的名称（可重名覆盖）。 */
    val name: String = "",
    val provider: String = "",
    /** 已存储时的掩码，如 ••••1234。 */
    val keyHint: String = "",
    val stored: Boolean = false,
)

data class V2ConversationSource(val taskId: String, val title: String)

data class V2Message(
    val role: V2MessageRole,
    val text: String,
    val time: String,
    /** 消息时间戳（epoch 秒，UTC）；用于日期分隔显示今天 / 昨天 / 具体日期。 */
    val createdAtEpoch: Long? = null,
    /** 服务端消息 id：LazyColumn 的稳定 key，流式刷新时不重建整列。空串时 UI 用下标兜底。 */
    val id: String = "",
    /** text = 普通消息；handoff = 版本化 Agent 交接；attachments = 附件消息；design_card = 设计稿卡片；
     *  plan_card = 实施计划；artifact_card = 已发布的页面 / 文档；decision = 待审批；
     *  decision_result = 审批结果；secure_input = 安全输入卡片；secure_input_result = 密钥已保存回执。 */
    val kind: String = "text",
    /** kind = attachments 时的文件清单。 */
    val attachments: List<V2MessageFile> = emptyList(),
    /** kind = design_card 时的设计稿信息。 */
    val designCard: V2DesignCard? = null,
    /** kind = artifact_card 时的产物信息（页面 / 文档）。 */
    val artifactCard: V2ArtifactCard? = null,
    /** kind = plan_card 时的计划信息。 */
    val planCard: V2PlanCard? = null,
    /** kind = decision / decision_result 时的审批信息。 */
    val approvalCard: V2ApprovalCard? = null,
    /** kind = secure_input 时的安全输入卡片。 */
    val secureInputCard: V2SecureInputCard? = null,
    /** kind = widget_card / generative_card 时的原生生成式 UI 卡片。 */
    val widgetCard: V2GenerativeWidgetCard? = null,
    /** run_finished 关联的 Run：有值时答案上方显示「任务耗时」入口。 */
    val runId: String = "",
    /** kind = handoff 时的交接双方（平台自动生成的 Agent 交接卡）。 */
    val handoffFrom: String = "",
    val handoffTo: String = "",
    val delegatedTaskId: String? = null,
    val delegationError: String? = null,
    val delegatedDescription: String? = null,
    val delegatedAgent: String? = null,
    val delegatedModel: String? = null,
    val conversationSources: List<V2ConversationSource> = emptyList(),
)

/**
 * 执行轨迹的一项：思考刻度或一次命令调用。
 *
 * 来自任务实时流的 `run_event`（kind = thinking / tool / error），
 * 只在本次会话里累积展示；对话历史仍以 run_finished 的最终答复为准。
 */
data class V2RunItem(
    val id: String,
    /** thinking / tool / error */
    val kind: String,
    val text: String = "",
    val name: String = "",
    val detail: String = "",
    val output: String = "",
    val status: String = "",
    /** command / read / write / other：实时累加概览计数用。 */
    val category: String = "",
    /** 该次工具调用触及的文件路径（服务端从入参提取）。 */
    val paths: List<String> = emptyList(),
    /** step_start：一轮模型调用的起点（没有推理文本时显示「思考中」） */
    val phase: String = "",
    /** 该项是不是「正在进行」（最近到达的那一项） */
    val live: Boolean = false,
)

data class V2Conversation(
    val id: String,
    val agentId: String,
    val title: String,
    val device: String,
    val source: String,
    val updated: String,
    val unread: Int,
    val messages: List<V2Message>,
    /** 最近一轮任务状态；为空时列表只显示设备与 Agent。 */
    val status: V2TaskStatus? = null,
    /** 状态副行文案（如「已完成，改动已落盘」）；为空时按 [status] 兜底。 */
    val statusNote: String? = null,
    /** Only a real request may mark a conversation as needing action, never an unknown status. */
    val needsDecision: Boolean = false,
)

enum class V2Risk { HIGH, MEDIUM, LOW }

data class V2Impact(val key: String, val value: String, val danger: Boolean = false)

data class V2Decision(
    val id: String,
    val risk: V2Risk,
    val age: String,
    val agentId: String,
    val title: String,
    val reason: String,
    val eta: String,
    val reversible: Boolean,
    val taskTitle: String,
    val impact: List<V2Impact>,
    val sql: String,
    val notes: List<String>,
    val taskId: String = "",
)

enum class V2TaskStatus { RUNNING, WAITING, QUEUED, DONE, FAILED, CANCELED }

/** 服务端任务状态字符串 → 界面枚举；未知状态按「等待」处理（保留继续轮询的行为）。 */
internal fun String.toV2TaskStatus(): V2TaskStatus = when (this) {
    "running" -> V2TaskStatus.RUNNING
    "waiting_for_user_decision" -> V2TaskStatus.WAITING
    "pending", "queued" -> V2TaskStatus.QUEUED
    "done", "completed", "succeeded" -> V2TaskStatus.DONE
    "failed", "error" -> V2TaskStatus.FAILED
    "canceled", "cancelled" -> V2TaskStatus.CANCELED
    else -> V2TaskStatus.WAITING
}

/** 队列分区顺序：执行中永远在最前，其次等待确认 / 排队中，其余保持后端原序。 */
internal val V2TaskStatus.queueRank: Int
    get() = when (this) {
        V2TaskStatus.RUNNING -> 0
        V2TaskStatus.WAITING -> 1
        V2TaskStatus.QUEUED -> 2
        else -> 3
    }

/** 是否已结束（完成 / 失败 / 取消）。 */
internal val V2TaskStatus.isFinished: Boolean
    get() = this == V2TaskStatus.DONE || this == V2TaskStatus.FAILED || this == V2TaskStatus.CANCELED

/** 是否还能被用户中止（执行中或等待确认）。 */
internal val V2TaskStatus.isActive: Boolean
    get() = this == V2TaskStatus.RUNNING || this == V2TaskStatus.WAITING

/** 「等待」分类：等待确认 + 排队中。 */
internal val V2TaskStatus.isWaiting: Boolean
    get() = this == V2TaskStatus.WAITING || this == V2TaskStatus.QUEUED

data class V2Task(
    val id: String,
    val title: String,
    val agentId: String,
    val priority: String,
    val status: V2TaskStatus,
    val progress: Int,
    val note: String? = null,
)

// ------------------------------------------------------------------ 运行时注册表

const val ALL_DEVICES = "全部设备"

/**
 * 运行时数据注册表。
 *
 * 模型选择只展示后端 `GET /agents` 返回的原生模型 + 已启用密钥库模型；
 * 注册表初始为空，不再内置任何演示 Agent / 设备 / 模型名，避免登录后
 * 在首个刷新返回前把不可用的花名当成可选项。
 */
object V2Registry {
    var agents: List<V2Agent> by mutableStateOf(emptyList())
    var devices: List<V2Device> by mutableStateOf(emptyList())
    var models: List<String> by mutableStateOf(emptyList())
    /** 独立目录为空时，不得借用 DSH 或其他 Agent 的模型。 */
    var agentModels: Map<String, List<V2ModelOption>> by mutableStateOf(emptyMap())
}

/** 只收敛界面名称；Agent 的 UUID、注册表 ID 和 runtime ID 始终保留原值。 */
internal fun agentDisplayName(rawName: String): String {
    val name = rawName.trim()
    return when {
        name.equals("flux-builtin", ignoreCase = true) -> "flux"
        name.equals("flux agent", ignoreCase = true) -> "flux"
        name.endsWith("-agent", ignoreCase = true) && name.length > "-agent".length ->
            name.dropLast("-agent".length).lowercase()
        else -> name
    }
}

private val unknownAgent = V2Agent("unknown", "Flux Agent", "未配置", 0, 0, V2Colors.accent)

/** 后端没有配置任何 Agent 时的兜底：任务仍然可以创建，由服务端选择默认 Agent。 */
private val fallbackAgent = V2Agent("", "Flux 默认 Agent", "尚未配置 Agent", 0, 0, V2Colors.accent)

fun demoAgent(id: String): V2Agent =
    V2Registry.agents.firstOrNull { it.id == id }
        ?: if (id.isBlank()) fallbackAgent else unknownAgent.copy(id = id, name = agentDisplayName(id.take(12)))

internal const val CREW_RUNTIME = "kiro-crew"
internal const val CREW_NAME = "Kiro Crew · Flux"

fun agentsForDevice(deviceName: String): List<V2AgentOption> {
    val devices = V2Registry.devices
    val configured = devices.filter { deviceName == ALL_DEVICES || it.name == deviceName }
        .flatMap { it.agents }.associateBy { it.agentId }
    return V2Registry.agents.mapNotNull { agent ->
        if (agent.runtime == "kiro" || (devices.isNotEmpty() && agent.id !in configured)) return@mapNotNull null
        val models = V2Registry.agentModels[agent.id] ?: configured[agent.id]?.models.orEmpty()
        V2AgentOption(agent, when {
            agent.sdkReady == false -> emptyList()
            agent.runtime == CREW_RUNTIME -> models.filter { !it.keyId.isNullOrBlank() && it.builtin == null }
            else -> models
        })
    }
}

internal fun List<V2ModelOption>.nativeDefault() =
    firstOrNull { it.model.isNotBlank() && it.keyId == null && it.builtin == null && !it.loginRequired }

internal fun V2Agent.draftMode(current: String = "normal"): String = when {
    permissionModes.isEmpty() || current in permissionModes -> current
    "normal" in permissionModes -> "normal"
    else -> "plan"
}

internal fun V2ChatState.switchDraftAgent(next: V2Agent) =
    if (agentId == next.id) this else copy(agentId = next.id, permissionModes = next.permissionModes,
        permissionMode = next.draftMode(permissionMode), model = "", modelKeyId = null, builtin = null)

/** A stale selection must not be silently replaced by a different channel or by the server default. */
internal fun V2ChatState.selectionIssue(agent: V2Agent?, options: List<V2ModelOption>, files: Boolean): String? {
    if (isAssistant) return null
    if (agent == null || agent.id != agentId) return "当前 Agent 不可用，请重新选择"
    if (agent.sdkReady == false) return "此设备的 Agent 尚未就绪，请在电脑端检查接入状态"
    if (agent.runtime == CREW_RUNTIME && (permissionMode != "normal" || files)) return "$CREW_NAME 仅支持正常模式文字对话"
    if (agent.permissionModes.isNotEmpty() && permissionMode !in agent.permissionModes) return "请切换到此 Agent 支持的权限模式"
    if (builtin != null && !BuiltinPolicy.allows(builtin)) return BuiltinPolicy.RESELECT
    if (builtin != null && (permissionMode != "normal" || files || handoff != null)) return "内置网关仅支持正常模式文字对话"
    if (model.isBlank()) return when {
        options.isEmpty() -> "当前 Agent 暂无可用模型，请切换 Agent 或检查配置"
        options.all { it.keyId == "flux:builtin" } -> options.first().sourceKind
        else -> "请先选择模型与来源"
    }
    if (options.none { !it.loginRequired && it.keyId != "flux:builtin" &&
            it.model == model && it.keyId == modelKeyId && it.builtin == builtin }) {
        return "当前模型或授权已变更，请重新选择"
    }
    return null
}

/**
 * 当前选中 Agent 的模型清单。
 *
 * Agent 与模型不是一个下拉里的两级菜单：切换 Agent 后，模型入口必须立刻只展示
 * 新 Agent 实际支持的模型（后端 `spec.models` + 已启用 `spec.key_models`）。
 * 找不到对应 Agent 时返回空列表，让 UI 明确禁用模型入口，而不是沿用上一个 Agent 的模型。
 */
fun modelsForAgent(options: List<V2AgentOption>, agentId: String?): List<V2ModelOption> =
    options.firstOrNull { it.agent.id == agentId }?.models.orEmpty()

fun deviceKind(name: String): V2DeviceKind =
    V2Registry.devices.firstOrNull { it.name == name }?.kind ?: V2DeviceKind.LAPTOP

val demoConversations = listOf(
    V2Conversation(
        id = "c-4821",
        agentId = "arch",
        title = "生产库迁移方案确认",
        device = "MacBook Pro",
        source = "desktop",
        updated = "2 分钟前",
        unread = 2,
        messages = listOf(
            V2Message(V2MessageRole.SYSTEM, "Flux Cloud Kernel v2.1 · 会话已加密", "02:14:02"),
            V2Message(
                V2MessageRole.AGENT,
                "我在。可以让我检查集群、回滚部署，或者解释任何一条待决策的影响。",
                "02:14:06",
            ),
        ),
    ),
    V2Conversation(
        id = "c-4820",
        agentId = "ops",
        title = "多架构镜像构建失败",
        device = "MacBook Pro",
        source = "desktop",
        updated = "18 分钟前",
        unread = 0,
        messages = listOf(
            V2Message(V2MessageRole.SYSTEM, "Flux Cloud Kernel v2.1 · 会话已加密", "01:58:20"),
            V2Message(V2MessageRole.USER, "Docker 镜像多架构构建为什么失败了？", "01:58:31"),
            V2Message(
                V2MessageRole.AGENT,
                "arm64 基础镜像在拉取阶段超时，已自动重试 2 次；建议先预热节点缓存，再重跑一次构建。",
                "01:58:39",
            ),
        ),
    ),
    V2Conversation(
        id = "c-4818",
        agentId = "sec",
        title = "高权限令牌隔离确认",
        device = "iPhone",
        source = "mobile",
        updated = "1 小时前",
        unread = 0,
        messages = listOf(
            V2Message(V2MessageRole.SYSTEM, "本机会话 · 端到端加密", "00:52:10"),
            V2Message(V2MessageRole.USER, "3 个异常令牌先全部隔离，别影响在线业务。", "00:52:16"),
            V2Message(
                V2MessageRole.AGENT,
                "已隔离 3 个令牌，相关服务转只读运行；恢复写权限需要重新签发。",
                "00:52:24",
            ),
        ),
    ),
    V2Conversation(
        id = "c-4815",
        agentId = "arch",
        title = "扩容与副本数调整",
        device = "MacBook Pro",
        source = "desktop",
        updated = "昨天",
        unread = 0,
        messages = listOf(
            V2Message(V2MessageRole.SYSTEM, "Flux Cloud Kernel v2.1 · 会话已加密", "22:41:08"),
            V2Message(V2MessageRole.USER, "峰值前要把 api 副本扩到几个？", "22:41:15"),
            V2Message(
                V2MessageRole.AGENT,
                "6 提到 8 即可，数据库连接池仍有余量；峰值后自动回收 2 个副本。",
                "22:41:23",
            ),
        ),
    ),
    V2Conversation(
        id = "c-4809",
        agentId = "ops",
        title = "回滚脚本评审",
        device = "MacBook Pro",
        source = "desktop",
        updated = "10 月 20 日",
        unread = 0,
        messages = listOf(
            V2Message(V2MessageRole.SYSTEM, "Flux Cloud Kernel v2.1 · 会话已加密", "19:12:44"),
            V2Message(V2MessageRole.USER, "回滚脚本里要不要先锁表？", "19:12:52"),
            V2Message(
                V2MessageRole.AGENT,
                "不需要。脚本按批次回滚并校验主键，锁表会放大停顿；建议保留自动重试。",
                "19:13:01",
            ),
        ),
    ),
)

val demoDecisions = listOf(
    V2Decision(
        id = "d-1041",
        risk = V2Risk.HIGH,
        age = "2 分钟前",
        agentId = "arch",
        title = "执行生产库 schema 迁移",
        reason = "user_profiles 的 P95 查询已涨到 840ms，新增复合索引后预计降到 60ms；迁移放在低峰窗口，单表锁约 12 秒。预发库已完整回放两次，未出现锁等待堆积。",
        eta = "约 12 秒",
        reversible = true,
        taskTitle = "生产库 schema 迁移",
        impact = listOf(
            V2Impact("影响行数", "1.2M"),
            V2Impact("涉及表", "3"),
            V2Impact("可回滚", "是"),
        ),
        sql = "ALTER TABLE user_profiles\n  ADD INDEX idx_active_seen\n  (last_active_at, status);",
        notes = listOf("快照 snap-20261022-0210 已生成", "失败自动回滚已开启", "执行窗口 02:00–04:00"),
    ),
    V2Decision(
        id = "d-1042",
        risk = V2Risk.MEDIUM,
        age = "6 分钟前",
        agentId = "ops",
        title = "滚动重启 API 网关集群",
        reason = "v2.3.9 内存泄漏补丁已通过预发 48 小时压测；逐节点摘流重启，长连接不会中断。单节点摘流 30 秒，健康检查通过后再推进下一台。",
        eta = "约 90 秒",
        reversible = true,
        taskTitle = "网关集群滚动重启",
        impact = listOf(
            V2Impact("节点", "6"),
            V2Impact("数据变更", "0"),
            V2Impact("可回滚", "是"),
        ),
        sql = "kubectl rollout restart -n prod\n  deploy/api-gateway",
        notes = listOf("每节点摘流 30 秒", "健康检查通过后继续", "异常自动暂停 rollout"),
    ),
    V2Decision(
        id = "d-1043",
        risk = V2Risk.MEDIUM,
        age = "11 分钟前",
        agentId = "sec",
        title = "隔离 3 个异常高权限令牌",
        reason = "3 个令牌在非工作时间从境外 IP 调用管理接口，建议先隔离阻断，再排查来源与签发记录。安全值班已同步，隔离后可随时恢复。",
        eta = "约 5 秒",
        reversible = false,
        taskTitle = "隔离异常高权限令牌",
        impact = listOf(
            V2Impact("令牌", "3 个"),
            V2Impact("影响服务", "14"),
            V2Impact("可回滚", "否", danger = true),
        ),
        sql = "flux token revoke tk_9f2a tk_4c07 tk_b81d\n  --reason abnormal-ip --notify secops",
        notes = listOf("令牌清单已备份到安全库", "隔离后服务转只读运行", "需重新签发才能恢复写权限"),
    ),
    V2Decision(
        id = "d-1044",
        risk = V2Risk.LOW,
        age = "18 分钟前",
        agentId = "arch",
        title = "灰度发布 web-console v2.4.0",
        reason = "本次只改图表渲染与文案，预发回归全部通过；先放 5% 流量观察 30 分钟，异常自动回切。发布期间每 30 秒刷新一次灰度指标。",
        eta = "约 30 分钟",
        reversible = true,
        taskTitle = "灰度发布 web-console v2.4.0",
        impact = listOf(
            V2Impact("流量", "5%"),
            V2Impact("服务", "2"),
            V2Impact("可回滚", "是"),
        ),
        sql = "flux release promote web-console@2.4.0\n  --canary 5% --watch 30m",
        notes = listOf("灰度组：internal-beta", "观察指标：错误率、LCP", "异常自动回切 v2.3.9"),
    ),
)

val demoTasks = listOf(
    V2Task("t-301", "API 接口自动化回归测试", "ops", "P1", V2TaskStatus.RUNNING, 62),
    V2Task("t-302", "生成迁移回滚脚本", "arch", "P2", V2TaskStatus.WAITING, 0),
    V2Task(
        "t-303",
        "Docker 镜像多架构构建",
        "ops",
        "P1",
        V2TaskStatus.FAILED,
        0,
        note = "arm64 基础镜像拉取超时，已自动重试 2 次",
    ),
    V2Task("t-304", "静态代码安全扫描", "sec", "P2", V2TaskStatus.DONE, 100),
    V2Task("t-305", "清理 90 天前的构建缓存", "ops", "P3", V2TaskStatus.CANCELED, 0),
)

val demoChatSuggestions = listOf("集群现在怎么样？", "回滚最近一次部署", "查看异常日志", "给出扩容建议")

/** 与 demo 的回复规则逐字一致。 */
fun demoAgentReply(input: String): String = when {
    Regex("集群|状态|怎么样").containsMatchIn(input) ->
        "6 个节点全部在线，平均负载 38%，P95 延迟 112ms；近 15 分钟没有新的 ERROR。"
    Regex("回滚").containsMatchIn(input) ->
        "最近一次部署是 v2.3.9，回滚会影响 2 个服务、约 40 秒；需要你在队列里发起后长按确认。"
    Regex("日志|异常").containsMatchIn(input) ->
        "过去 15 分钟捕获 2 条 WARN、0 条 ERROR，摘要已推送到右上角日志抽屉。"
    Regex("扩容|建议").containsMatchIn(input) ->
        "峰值前把 api 副本从 6 提到 8 即可；数据库连接池仍有余量，不需要改配置。"
    else -> "收到「$input」。我正在解析意图并调度最近的 Agent 处理，结果会进入任务队列。"
}
