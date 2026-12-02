package top.qiuli55.flux.mobile.core.navigation

import java.net.URI
import java.net.URLEncoder

/**
 * 路由所属的一级分区，只用于分组、文档与测试统计。
 *
 * 用户可见的 Tab 文案只在 `res/values/strings.xml` 定义一次，
 * 这里刻意不保存「对话 / 创作 / 我的」等界面文字（docs/ENGINEERING.md 5.8）。
 */
enum class FluxTab {
    CHAT,
    CREATE,
    BROWSER,
    ME,
    AUTH,
}

/**
 * 路由参数类型与校验规则（00 第 4.3、4.4 节）。
 *
 * 所有校验都是纯函数，导航前、深链解析时、`next` 白名单匹配时共用同一套规则，
 * 避免三个入口各写一份。
 */
enum class RouteParamType(val description: String) {
    /** 标准 UUID（大小写均可）。 */
    UUID("UUID"),

    /** 设计稿 ID：`^[a-z0-9][a-z0-9-]{0,63}$`（规则来自 00 第 4.3 节）。 */
    DESIGN_ID("设计稿 ID"),

    /** 连接器 ID：内置小写 ID，或自定义连接器的 32 位十六进制 ID。 */
    CONNECTOR_ID("连接器 ID"),

    /** 不透明 ID：服务端未约定 UUID 的 ID（项目助理、提醒、整理任务等）。 */
    OPAQUE_ID("不透明 ID"),

    /** 邮箱，仅用于展示或表单预填，不作为身份凭据。 */
    EMAIL("邮箱"),

    /** 邮箱验证码 / 重置验证码，4–8 位数字。 */
    VERIFICATION_CODE("验证码"),

    /** 仅 http / https 的网址。 */
    URL("http/https 网址"),

    /** 非空短字符串，用于 state、reason、origin 等。 */
    NON_EMPTY("非空文本"),

    /** 登录后回跳的内部路由名，最终仍需经 LoginGate 白名单校验。 */
    INTERNAL_ROUTE("内部路由名"),

    /** `create/home` 的类型筛选。 */
    CREATE_FILTER("筛选值"),

    /** 订阅账号服务方：`chatgpt` / `claude`（Gemini 有独立路由）。 */
    SUBSCRIPTION_PROVIDER("订阅服务方"),

    /** 密钥服务方，可含 `gemini`。 */
    KEY_PROVIDER("密钥服务方"),

    /** GitHub 授权结果。 */
    CONNECTOR_OUTCOME("授权结果"),
    ;

    fun isValid(raw: String): Boolean = when (this) {
        UUID -> uuidRegex.matches(raw)
        DESIGN_ID -> designIdRegex.matches(raw)
        CONNECTOR_ID -> connectorIdRegex.matches(raw)
        OPAQUE_ID -> opaqueIdRegex.matches(raw)
        EMAIL -> raw.length <= MAX_EMAIL_LENGTH && emailRegex.matches(raw)
        VERIFICATION_CODE -> verificationCodeRegex.matches(raw)
        URL -> isHttpUrl(raw)
        NON_EMPTY -> raw.isNotBlank() && raw.length <= MAX_TEXT_LENGTH && raw.none { it == '\n' || it == '\r' }
        INTERNAL_ROUTE ->
            raw.isNotBlank() &&
                raw.length <= MAX_ROUTE_LENGTH &&
                !raw.startsWith("/") &&
                !raw.contains('\\') &&
                !raw.contains('?') &&
                !raw.contains('#') &&
                !raw.contains("..") &&
                !raw.contains("://") &&
                raw.none { it.isWhitespace() }
        CREATE_FILTER -> raw in CREATE_FILTER_VALUES
        SUBSCRIPTION_PROVIDER -> raw in SUBSCRIPTION_PROVIDER_VALUES
        KEY_PROVIDER -> raw in KEY_PROVIDER_VALUES
        CONNECTOR_OUTCOME -> raw in CONNECTOR_OUTCOME_VALUES
    }

    companion object {
        private const val MAX_EMAIL_LENGTH = 254
        private const val MAX_TEXT_LENGTH = 512
        private const val MAX_ROUTE_LENGTH = 512

        private val uuidRegex = Regex(
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
        )
        private val designIdRegex = Regex("^[a-z0-9][a-z0-9-]{0,63}$")
        private val connectorIdRegex = Regex("^([a-z][a-z0-9-]{0,31}|[0-9a-f]{32})$")
        private val opaqueIdRegex = Regex("^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
        private val emailRegex = Regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$")
        private val verificationCodeRegex = Regex("^[0-9]{4,8}$")

        val CREATE_FILTER_VALUES: Set<String> = setOf("all", "doc", "design", "page")
        val SUBSCRIPTION_PROVIDER_VALUES: Set<String> = setOf("chatgpt", "claude")
        val KEY_PROVIDER_VALUES: Set<String> = setOf("chatgpt", "claude", "gemini")
        val CONNECTOR_OUTCOME_VALUES: Set<String> = setOf("success", "failed")

        private fun isHttpUrl(raw: String): Boolean = try {
            val uri = URI(raw)
            val scheme = uri.scheme?.lowercase()
            (scheme == "http" || scheme == "https") && !uri.host.isNullOrBlank()
        } catch (_: Exception) {
            false
        }
    }
}

/**
 * 路由参数声明。
 *
 * 是否必填由 [FluxRoute.Spec.pattern] 决定：出现在 `?` 之前（路径段）的参数必填，
 * 出现在查询串里的参数可选。
 */
data class RouteParam(
    val name: String,
    val type: RouteParamType,
)

/**
 * 一条已登记的路由。
 *
 * @param pattern Navigation Compose 使用的模式：路径参数写作 `{name}`，
 *   可选参数写作 `?name={name}`。例：`chat/thread/{taskId}`、`browser?url={url}`。
 * @param params 参数名与类型；必须与 [pattern] 中的占位符一一对应。
 * @param needsLogin 是否需要登录（未登录时由登录门槛先进入 `auth/login?next=…`）。
 * @param showsBottomBar 是否显示底部三大 Tab；按 00 第 5.2 节只有一级页为 true。
 * @param ownerModule 唯一拥有该路由的模块，例如 `:feature:chat-thread`。
 * @param source 来源规格 / 裁定，写入 `docs/ROUTES.md`。
 * @param tab 一级分区，仅用于分组、文档与测试统计。
 */
data class FluxRoute(
    val pattern: String,
    val params: List<RouteParam> = emptyList(),
    val needsLogin: Boolean,
    val showsBottomBar: Boolean = false,
    val ownerModule: String,
    val source: String,
    val tab: FluxTab,
) {
    init {
        require(pattern.isNotBlank()) { "路由 pattern 不能为空" }
        require(!pattern.startsWith("/")) { "路由 pattern 不能以 / 开头：$pattern" }
        require(!pattern.contains("://")) { "路由 pattern 不能是完整 URL：$pattern" }
        require(ownerModule.startsWith(":")) { "ownerModule 必须写成模块路径：$ownerModule" }
        require(source.isNotBlank()) { "路由必须登记来源：$pattern" }
        require(params.map { it.name }.distinct().size == params.size) {
            "路由参数名重复：$pattern"
        }
        val placeholders = PLACEHOLDER_REGEX.findAll(pattern).map { it.groupValues[1] }.toSet()
        require(placeholders == params.map { it.name }.toSet()) {
            "路由 $pattern 的占位符 $placeholders 与参数声明 ${params.map { it.name }} 不一致"
        }
    }

    /** 不含查询串的路由名，也是 `docs/ROUTES.md` 中登记的名字。 */
    val routeName: String get() = pattern.substringBefore('?')

    /** 不含查询串的模式，用于路径逐段匹配。 */
    val pathPattern: String get() = pattern.substringBefore('?')

    fun param(name: String): RouteParam? = params.firstOrNull { it.name == name }

    /** 参数是否位于路径段（必填）。 */
    fun isRequired(name: String): Boolean = pathPattern.contains("{$name}")

    /**
     * 用参数拼出可导航的具体路径。
     *
     * 缺必填参数、参数类型不合法或出现未声明的参数时抛 [IllegalArgumentException]；
     * 可选参数没有传入时直接省略。
     */
    fun buildPath(args: Map<String, String> = emptyMap()): String {
        val unknown = args.keys - params.map { it.name }.toSet()
        require(unknown.isEmpty()) { "路由 $pattern 收到未声明的参数：$unknown" }

        val path = PLACEHOLDER_REGEX.replace(pathPattern) { match ->
            val name = match.groupValues[1]
            val value = args[name] ?: throw IllegalArgumentException("路由 $pattern 缺少必填参数 $name")
            val type = requireNotNull(param(name)).type
            require(type.isValid(value)) { "路由 $pattern 的参数 $name 不合法：$value" }
            encode(value)
        }

        val query = params
            .filterNot { isRequired(it.name) }
            .mapNotNull { param ->
                val value = args[param.name] ?: return@mapNotNull null
                require(param.type.isValid(value)) {
                    "路由 $pattern 的参数 ${param.name} 不合法：$value"
                }
                "${param.name}=${encode(value)}"
            }

        return if (query.isEmpty()) path else "$path?${query.joinToString("&")}"
    }

    /** 参数是否齐全且合法。 */
    fun accepts(args: Map<String, String>): Boolean = runCatching { buildPath(args) }.isSuccess

    private fun encode(value: String): String = URLEncoder.encode(value, Charsets.UTF_8.name())

    companion object {
        private val PLACEHOLDER_REGEX = Regex("\\{([A-Za-z][A-Za-z0-9]*)}")
    }
}

/** 路径匹配结果：命中的路由与已校验的参数。 */
data class RouteMatch(
    val route: FluxRoute,
    val args: Map<String, String>,
)
