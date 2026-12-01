package top.qiuli55.flux.mobile.core.network.catalog

/** 接口来源；决定用哪个客户端与哪个基址（ENGINEERING 5.5.2）。 */
enum class Source {
    /** Flux 后端，经账号服务中转到选中设备：`{cloud}/api/devices/{deviceId}/p`。 */
    FLUX_BACKEND,

    /** 账号服务：`{cloud}/api/...`。 */
    ACCOUNT_SERVICE,
}

/** 端点就绪状态（ENGINEERING 5.5.2）。 */
enum class Status {
    /** main 已有，正常调用。 */
    EXISTING,

    /** Flux 后端待新增（BE 包），方法存在但受功能开关控制。 */
    PENDING_BACKEND,

    /** 待账号服务方案；方法与 DTO 可先写好，默认关闭，不得在正式构建里打开。 */
    PENDING_ACCOUNT_SERVICE,

    /** App 不得调用（扫描规则）。 */
    FORBIDDEN,
}

/**
 * 401 续期后的重放策略（ENGINEERING 5.2.3）。
 *
 * 只能在登记表声明，调用处不能覆盖。
 */
enum class ReplayPolicy {
    /** 不重放。 */
    NONE,

    /** GET 在强制续期后重发一次。 */
    GET_ONCE,

    /**
     * 发送消息类写请求：强制续期后重发一次，前提是请求体带 `client_message_id`
     * 且请求头 `Idempotency-Key` 同值。
     */
    ONCE_AFTER_REFRESH,
}

private val WRITE_METHODS = setOf("POST", "PUT", "PATCH", "DELETE")
private val PLACEHOLDER = Regex("\\{[^}]+}")

/**
 * 一个接口端点。
 *
 * @property id 04 第 2.2 节总表编号；新增接口从 95 起顺序申请。
 * @property method HTTP 方法，必须大写。
 * @property pathTemplate 相对来源基址的路径，例如 `/api/v1/tasks/{task_id}/messages`。
 * @property source 接口来源。
 * @property status 就绪状态。
 * @property replay 401 续期后的重放策略。
 * @property featureFlag 需要功能开关时写 `features.*`；否则为 null。
 */
data class Endpoint(
    val id: Int,
    val method: String,
    val pathTemplate: String,
    val source: Source,
    val status: Status,
    val replay: ReplayPolicy,
    val featureFlag: String? = null,
) {
    init {
        require(id > 0) { "端点编号必须为正数：$id" }
        require(method == method.uppercase()) { "HTTP 方法必须大写：$method" }
        require(method in setOf("GET", "POST", "PUT", "PATCH", "DELETE")) {
            "不支持的 HTTP 方法：$method"
        }
        require(pathTemplate.startsWith("/")) { "路径必须以 / 开头：$pathTemplate" }
        require(!pathTemplate.contains("?") && !pathTemplate.contains("#")) {
            "路径模板不能包含查询参数或片段：$pathTemplate"
        }
        require(status != Status.FORBIDDEN || replay == ReplayPolicy.NONE) {
            "禁止调用的端点不能配置重放：$pathTemplate"
        }
    }

    /** 是否为写请求（需要 Idempotency-Key）。 */
    val isWrite: Boolean get() = method in WRITE_METHODS

    /** 模板中的参数个数。 */
    val parameterCount: Int get() = PLACEHOLDER.findAll(pathTemplate).count()

    /**
     * 用位置参数填充路径模板，例如 `TASK_SEND_MESSAGE.format(taskId)`。
     */
    fun format(vararg values: String): String {
        require(values.size == parameterCount) {
            "${pathTemplate} 需要 $parameterCount 个参数，实际 ${values.size} 个"
        }
        var index = 0
        return PLACEHOLDER.replace(pathTemplate) { values[index++] }
    }

    /** 用命名参数填充路径模板。 */
    fun formatNamed(values: Map<String, String>): String =
        PLACEHOLDER.replace(pathTemplate) { match ->
            val name = match.value.removeSurrounding("{", "}")
            values[name] ?: throw IllegalArgumentException("缺少路径参数：$name")
        }

    /** 方法 + 实际路径是否命中本端点（忽略 query）。 */
    fun matches(method: String, path: String): Boolean {
        if (!this.method.equals(method, ignoreCase = true)) return false
        val cleanPath = path.substringBefore('?').substringBefore('#')
        val templateSegments = pathTemplate.trim('/').split('/')
        val actualSegments = cleanPath.trim('/').split('/')
        if (templateSegments.size != actualSegments.size) return false
        return templateSegments.zip(actualSegments).all { (template, actual) ->
            (template.startsWith("{") && template.endsWith("}")) || template == actual
        }
    }

    /** 该端点路径是否落在 [prefix] 下（含自身）。 */
    fun isUnder(prefix: String): Boolean =
        pathTemplate == prefix || pathTemplate.startsWith("$prefix/")
}

/**
 * FE-03 端点登记表。
 *
 * 规则（ENGINEERING 5.5.2）：
 * * 每个 API 方法只能指向这里登记过的端点；
 * * 编号沿用 04 第 2.2 节，新增从 #95 起；
 * * `ReplayPolicy` 只在这里声明；
 * * 禁止的路径永远保留 [Status.FORBIDDEN] 记录，供扫描与测试使用。
 */
object EndpointCatalog {

    // ---------------------------------------------------------------- 账号服务（EXISTING）

    /** #1 邮箱登录。 */
    val AUTH_LOGIN = Endpoint(
        1, "POST", "/api/auth/login/token", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #2 一次性登录码换会话。 */
    val AUTH_EXCHANGE = Endpoint(
        2, "POST", "/api/auth/exchange", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #3 续期。 */
    val AUTH_REFRESH = Endpoint(
        3, "POST", "/api/auth/token", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #4 账号下的设备。 */
    val DEVICES = Endpoint(
        4, "GET", "/api/devices", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #8 发送重置密码邮件（main 已在用）。 */
    val AUTH_PASSWORD_FORGOT = Endpoint(
        8, "POST", "/api/auth/password/forgot", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #9 重置密码（main 已在用）。 */
    val AUTH_PASSWORD_RESET = Endpoint(
        9, "POST", "/api/auth/password/reset", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #95 邮件服务状态（main 已在用，04 总表未单列）。 */
    val AUTH_MAIL_STATUS = Endpoint(
        95, "GET", "/api/auth/mail-status", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #96 注册验证码（main 已在用）。 */
    val AUTH_REGISTER_SEND_CODE = Endpoint(
        96, "POST", "/api/auth/register/send-code", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #97 注册并换回会话（main 已在用）。 */
    val AUTH_REGISTER_TOKEN = Endpoint(
        97, "POST", "/api/auth/register/token", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #98 一次性网页登录地址（main 已在用）。 */
    val AUTH_WEB_SESSION = Endpoint(
        98, "POST", "/api/auth/web-session", Source.ACCOUNT_SERVICE, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #99 OAuth 授权页地址（main 已在生成，浏览器打开）。 */
    val AUTH_OAUTH_START = Endpoint(
        99, "GET", "/api/auth/oauth/{provider}/start", Source.ACCOUNT_SERVICE,
        Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    // ---------------------------------------------------------------- Flux 后端（EXISTING）

    /** #12 存活与环境。 */
    val HEALTH = Endpoint(
        12, "GET", "/api/v1/health", Source.FLUX_BACKEND, Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #13 执行 Agent 列表。 */
    val AGENTS = Endpoint(
        13, "GET", "/api/v1/agents", Source.FLUX_BACKEND, Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #15 对话列表。 */
    val TASKS = Endpoint(
        15, "GET", "/api/v1/tasks", Source.FLUX_BACKEND, Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #16 新建对话（首条消息，发送消息类）。 */
    val TASK_CREATE = Endpoint(
        16, "POST", "/api/v1/tasks", Source.FLUX_BACKEND, Status.EXISTING, ReplayPolicy.ONCE_AFTER_REFRESH,
    )

    /** #17 对话详情。 */
    val TASK_DETAIL = Endpoint(
        17, "GET", "/api/v1/tasks/{task_id}", Source.FLUX_BACKEND, Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #19 消息列表。 */
    val TASK_MESSAGES = Endpoint(
        19, "GET", "/api/v1/tasks/{task_id}/messages", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #20 发送消息（非终态，发送消息类）。 */
    val TASK_SEND_MESSAGE = Endpoint(
        20, "POST", "/api/v1/tasks/{task_id}/messages", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.ONCE_AFTER_REFRESH,
    )

    /** #21 续写（终态，发送消息类）。 */
    val TASK_CONTINUE = Endpoint(
        21, "POST", "/api/v1/tasks/{task_id}/continue", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.ONCE_AFTER_REFRESH,
    )

    /**
     * #22 开始一轮（空闲任务）。
     *
     * 请求体只有 `confirmation`，不携带用户消息与 `client_message_id`，
     * 不满足 5.2.3 的重发前提，因此不标 ONCE_AFTER_REFRESH。
     */
    val TASK_START = Endpoint(
        22, "POST", "/api/v1/tasks/{task_id}/start", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #23 停止这一轮。 */
    val TASK_CANCEL = Endpoint(
        23, "POST", "/api/v1/tasks/{task_id}/cancel", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #27 实时事件 SSE。 */
    val TASK_STREAM = Endpoint(
        27, "GET", "/api/v1/tasks/{task_id}/stream", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #28 实时事件轮询（中转模式）。 */
    val TASK_EVENTS = Endpoint(
        28, "GET", "/api/v1/tasks/{task_id}/events", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #32 上传附件（裸二进制）。 */
    val UPLOADS = Endpoint(
        32, "POST", "/api/v1/uploads", Source.FLUX_BACKEND, Status.EXISTING, ReplayPolicy.NONE,
    )

    /** #100 思考档位能力（04 总表未单列，main 已在用）。 */
    val AGENT_RUNTIME_THINKING = Endpoint(
        100, "GET", "/api/v1/agent-runtime/thinking", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.GET_ONCE,
    )

    /** #101 设置任务思考档位（04 总表未单列，main 已在用）。 */
    val TASK_THINKING_LEVEL = Endpoint(
        101, "POST", "/api/v1/tasks/{task_id}/thinking-level", Source.FLUX_BACKEND,
        Status.EXISTING, ReplayPolicy.NONE,
    )

    // ---------------------------------------------------------------- 电脑在线状态与排队（占位，待账号服务方案）

    /**
     * #102 电脑在线状态。
     *
     * 路径为占位，待账号服务方案；接口未就绪前用 RELAY_PROBE 过渡（5.2.7）。
     */
    val PRESENCE = Endpoint(
        102, "GET", "/api/presence", Source.ACCOUNT_SERVICE, Status.PENDING_ACCOUNT_SERVICE,
        ReplayPolicy.GET_ONCE, featureFlag = "features.computer_presence",
    )

    /** #103 排队任务列表（占位，待账号服务方案）。 */
    val QUEUE_LIST = Endpoint(
        103, "GET", "/api/queue", Source.ACCOUNT_SERVICE, Status.PENDING_ACCOUNT_SERVICE,
        ReplayPolicy.GET_ONCE, featureFlag = "features.queued_tasks",
    )

    /** #104 入队（占位，待账号服务方案）。 */
    val QUEUE_ENQUEUE = Endpoint(
        104, "POST", "/api/queue", Source.ACCOUNT_SERVICE, Status.PENDING_ACCOUNT_SERVICE,
        ReplayPolicy.NONE, featureFlag = "features.queued_tasks",
    )

    /** #105 取消排队（占位，待账号服务方案）。 */
    val QUEUE_CANCEL = Endpoint(
        105, "POST", "/api/queue/{queue_id}/cancel", Source.ACCOUNT_SERVICE,
        Status.PENDING_ACCOUNT_SERVICE, ReplayPolicy.NONE, featureFlag = "features.queued_tasks",
    )

    // ---------------------------------------------------------------- 禁止调用（扫描）

    /** 禁止：群组。 */
    val FORBIDDEN_GROUPS = Endpoint(
        9001, "GET", "/api/v1/groups", Source.FLUX_BACKEND, Status.FORBIDDEN, ReplayPolicy.NONE,
    )

    /** 禁止：自动化。 */
    val FORBIDDEN_AUTOMATIONS = Endpoint(
        9002, "GET", "/api/v1/automations", Source.FLUX_BACKEND, Status.FORBIDDEN, ReplayPolicy.NONE,
    )

    /** 禁止：文件库。 */
    val FORBIDDEN_FILE_LIBRARY = Endpoint(
        9003, "GET", "/api/v1/file-library", Source.FLUX_BACKEND, Status.FORBIDDEN, ReplayPolicy.NONE,
    )

    /** 禁止：桌面控制。 */
    val FORBIDDEN_DESKTOP = Endpoint(
        9004, "GET", "/api/v1/desktop/{path}", Source.FLUX_BACKEND, Status.FORBIDDEN, ReplayPolicy.NONE,
    )

    /** 禁止：终端。 */
    val FORBIDDEN_TERMINAL = Endpoint(
        9005, "GET", "/api/v1/terminal", Source.FLUX_BACKEND, Status.FORBIDDEN, ReplayPolicy.NONE,
    )

    /** 禁止：计费。 */
    val FORBIDDEN_BILLING = Endpoint(
        9006, "GET", "/api/v1/billing/{path}", Source.FLUX_BACKEND, Status.FORBIDDEN, ReplayPolicy.NONE,
    )

    /** 禁止：记忆。 */
    val FORBIDDEN_MEMORY = Endpoint(
        9007, "GET", "/api/v1/memory", Source.FLUX_BACKEND, Status.FORBIDDEN, ReplayPolicy.NONE,
    )

    /** 全部登记项（含禁止项）。 */
    val all: List<Endpoint> = listOf(
        AUTH_LOGIN,
        AUTH_EXCHANGE,
        AUTH_REFRESH,
        DEVICES,
        AUTH_PASSWORD_FORGOT,
        AUTH_PASSWORD_RESET,
        AUTH_MAIL_STATUS,
        AUTH_REGISTER_SEND_CODE,
        AUTH_REGISTER_TOKEN,
        AUTH_WEB_SESSION,
        AUTH_OAUTH_START,
        HEALTH,
        AGENTS,
        TASKS,
        TASK_CREATE,
        TASK_DETAIL,
        TASK_MESSAGES,
        TASK_SEND_MESSAGE,
        TASK_CONTINUE,
        TASK_START,
        TASK_CANCEL,
        TASK_STREAM,
        TASK_EVENTS,
        UPLOADS,
        AGENT_RUNTIME_THINKING,
        TASK_THINKING_LEVEL,
        PRESENCE,
        QUEUE_LIST,
        QUEUE_ENQUEUE,
        QUEUE_CANCEL,
        FORBIDDEN_GROUPS,
        FORBIDDEN_AUTOMATIONS,
        FORBIDDEN_FILE_LIBRARY,
        FORBIDDEN_DESKTOP,
        FORBIDDEN_TERMINAL,
        FORBIDDEN_BILLING,
        FORBIDDEN_MEMORY,
    )

    private val byId: Map<Int, Endpoint> = all.associateBy { it.id }

    /** 按编号取端点；不存在时抛异常（编程错误）。 */
    fun endpoint(id: Int): Endpoint =
        byId[id] ?: throw IllegalArgumentException("端点 #$id 未在 EndpointCatalog 登记")

    /** App 不得调用的路径前缀（04 / ENGINEERING 5.5.2）。 */
    val forbiddenPrefixes: List<String> = listOf(
        "/api/v1/groups",
        "/api/v1/automations",
        "/api/v1/file-library",
        "/api/v1/desktop",
        "/api/v1/terminal",
        "/api/v1/billing",
        "/api/v1/memory",
    )

    /** 是否命中禁止路径前缀。 */
    fun isForbiddenPath(path: String): Boolean {
        val clean = path.substringBefore('?').substringBefore('#')
        return forbiddenPrefixes.any { clean == it || clean.startsWith("$it/") }
    }

    /** 按来源 + 方法 + 实际路径查找登记项；未登记返回 null。 */
    fun find(source: Source, method: String, path: String): Endpoint? =
        all.firstOrNull { it.source == source && it.matches(method, path) }
}
