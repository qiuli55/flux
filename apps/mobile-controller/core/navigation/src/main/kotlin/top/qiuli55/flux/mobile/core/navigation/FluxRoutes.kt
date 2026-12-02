package top.qiuli55.flux.mobile.core.navigation

/**
 * 路由常量唯一来源（docs/ENGINEERING.md 5.5.1）。
 *
 * 路由名 = 00 第 4 节路由表原文；参数写作 `{camelCase}`。
 * 本对象只负责「定义 + 参数校验 + 路径匹配」，不包含任何页面实现。
 */
object FluxRoutes {

    object Auth {
        val Login = FluxRoute(
            pattern = "auth/login?next={next}",
            params = listOf(RouteParam("next", RouteParamType.INTERNAL_ROUTE)),
            needsLogin = false,
            ownerModule = ":feature:auth",
            source = "00 §4.3；ENGINEERING §5.5.1（next 只接受内部路由）",
            tab = FluxTab.AUTH,
        )
        val Register = FluxRoute(
            pattern = "auth/register",
            needsLogin = false,
            ownerModule = ":feature:auth",
            source = "00 §4.3",
            tab = FluxTab.AUTH,
        )
        val VerifyEmail = FluxRoute(
            pattern = "auth/verify-email?email={email}",
            params = listOf(RouteParam("email", RouteParamType.EMAIL)),
            needsLogin = false,
            ownerModule = ":feature:auth",
            source = "00 §4.3；ENGINEERING §5.5.1（验证码步骤）",
            tab = FluxTab.AUTH,
        )
        val Forgot = FluxRoute(
            pattern = "auth/forgot?email={email}",
            params = listOf(RouteParam("email", RouteParamType.EMAIL)),
            needsLogin = false,
            ownerModule = ":feature:auth",
            source = "00 §4.3",
            tab = FluxTab.AUTH,
        )
        val Reset = FluxRoute(
            pattern = "auth/reset?email={email}&code={code}",
            params = listOf(
                RouteParam("email", RouteParamType.EMAIL),
                RouteParam("code", RouteParamType.VERIFICATION_CODE),
            ),
            needsLogin = false,
            ownerModule = ":feature:auth",
            source = "00 §4.3；ENGINEERING §5.5.1（邮箱 + 验证码，不接受 token）",
            tab = FluxTab.AUTH,
        )
    }

    object Chat {
        val Home = FluxRoute(
            pattern = "chat/home",
            needsLogin = true,
            showsBottomBar = true,
            ownerModule = ":feature:chat-home",
            source = "00 §4.2",
            tab = FluxTab.CHAT,
        )
        val ThreadNew = FluxRoute(
            pattern = "chat/thread/new?agentId={agentId}",
            params = listOf(RouteParam("agentId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:chat-thread",
            source = "00 §4.3",
            tab = FluxTab.CHAT,
        )
        val Thread = FluxRoute(
            pattern = "chat/thread/{taskId}",
            params = listOf(RouteParam("taskId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:chat-thread",
            source = "00 §4.3",
            tab = FluxTab.CHAT,
        )
    }

    object Assistant {
        val Main = FluxRoute(
            pattern = "assistant/main",
            needsLogin = true,
            ownerModule = ":feature:assistant",
            source = "00 §4.3",
            tab = FluxTab.CHAT,
        )
        val Project = FluxRoute(
            pattern = "assistant/project/{paId}",
            params = listOf(RouteParam("paId", RouteParamType.OPAQUE_ID)),
            needsLogin = true,
            ownerModule = ":feature:assistant",
            source = "00 §4.3",
            tab = FluxTab.CHAT,
        )
        val ProjectHistory = FluxRoute(
            pattern = "assistant/project/{paId}/history/{taskId}",
            params = listOf(
                RouteParam("paId", RouteParamType.OPAQUE_ID),
                RouteParam("taskId", RouteParamType.UUID),
            ),
            needsLogin = true,
            ownerModule = ":feature:assistant",
            source = "00 §4.3",
            tab = FluxTab.CHAT,
        )
        val ProjectNew = FluxRoute(
            pattern = "assistant/project/new",
            needsLogin = true,
            ownerModule = ":feature:assistant",
            source = "00 §4.3",
            tab = FluxTab.CHAT,
        )
        val ProjectNewConfirm = FluxRoute(
            pattern = "assistant/project/new/confirm",
            needsLogin = true,
            ownerModule = ":feature:assistant",
            source = "00 §4.3",
            tab = FluxTab.CHAT,
        )
    }

    object Create {
        val Home = FluxRoute(
            pattern = "create/home?filter={filter}",
            params = listOf(RouteParam("filter", RouteParamType.CREATE_FILTER)),
            needsLogin = true,
            showsBottomBar = true,
            ownerModule = ":feature:create",
            source = "00 §4.2",
            tab = FluxTab.CREATE,
        )
        val Doc = FluxRoute(
            pattern = "create/doc/{artifactId}",
            params = listOf(RouteParam("artifactId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:create",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
        val DocEdit = FluxRoute(
            pattern = "create/doc/{artifactId}/edit",
            params = listOf(RouteParam("artifactId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:create",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
        val Design = FluxRoute(
            pattern = "create/design/{designId}",
            params = listOf(RouteParam("designId", RouteParamType.DESIGN_ID)),
            needsLogin = true,
            ownerModule = ":feature:create-design",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
        val DesignEdit = FluxRoute(
            pattern = "create/design/{designId}/edit",
            params = listOf(RouteParam("designId", RouteParamType.DESIGN_ID)),
            needsLogin = true,
            ownerModule = ":feature:create-design",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
        val Page = FluxRoute(
            pattern = "create/page/{artifactId}",
            params = listOf(RouteParam("artifactId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:create-page",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
        val PageEdit = FluxRoute(
            pattern = "create/page/{artifactId}/edit",
            params = listOf(RouteParam("artifactId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:create-page",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
    }

    object Organize {
        val Receive = FluxRoute(
            pattern = "organize/receive",
            needsLogin = true,
            ownerModule = ":feature:organize",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
        val Generate = FluxRoute(
            pattern = "organize/generate",
            needsLogin = true,
            ownerModule = ":feature:organize",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
        val Progress = FluxRoute(
            pattern = "organize/progress/{jobId}",
            params = listOf(RouteParam("jobId", RouteParamType.OPAQUE_ID)),
            needsLogin = true,
            ownerModule = ":feature:organize",
            source = "00 §4.3",
            tab = FluxTab.CREATE,
        )
    }

    object Browser {
        val Root = FluxRoute(
            pattern = "browser?url={url}&origin={origin}",
            params = listOf(
                RouteParam("url", RouteParamType.URL),
                RouteParam("origin", RouteParamType.NON_EMPTY),
            ),
            needsLogin = false,
            ownerModule = ":feature:browser",
            source = "00 §4.3、§7.2（url 只接受 http/https）",
            tab = FluxTab.BROWSER,
        )
        val Extract = FluxRoute(
            pattern = "browser/extract",
            needsLogin = true,
            ownerModule = ":feature:browser",
            source = "00 §4.3",
            tab = FluxTab.BROWSER,
        )
        val ExtractResult = FluxRoute(
            pattern = "browser/extract/result?artifactId={artifactId}",
            params = listOf(RouteParam("artifactId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:browser",
            source = "00 §4.3",
            tab = FluxTab.BROWSER,
        )
    }

    object Me {
        val Home = FluxRoute(
            pattern = "me/home",
            needsLogin = false,
            showsBottomBar = true,
            ownerModule = ":feature:me",
            source = "00 §4.2",
            tab = FluxTab.ME,
        )
        val Subscriptions = FluxRoute(
            pattern = "me/subscriptions",
            needsLogin = true,
            ownerModule = ":feature:me",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Subscription = FluxRoute(
            pattern = "me/subscriptions/{provider}",
            params = listOf(RouteParam("provider", RouteParamType.SUBSCRIPTION_PROVIDER)),
            needsLogin = true,
            ownerModule = ":feature:me",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Gemini = FluxRoute(
            pattern = "me/subscriptions/gemini",
            needsLogin = true,
            ownerModule = ":feature:me",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Connectors = FluxRoute(
            pattern = "me/connectors",
            needsLogin = true,
            ownerModule = ":feature:connectors",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val GitHub = FluxRoute(
            pattern = "me/connectors/github",
            needsLogin = true,
            ownerModule = ":feature:connectors",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val GitHubWaiting = FluxRoute(
            pattern = "me/connectors/github/waiting?state={state}",
            params = listOf(RouteParam("state", RouteParamType.NON_EMPTY)),
            needsLogin = true,
            ownerModule = ":feature:connectors",
            source = "00 §4.3、§7.1（state 只存在内存）",
            tab = FluxTab.ME,
        )
        val GitHubResult = FluxRoute(
            pattern = "me/connectors/github/result?outcome={outcome}&reason={reason}",
            params = listOf(
                RouteParam("outcome", RouteParamType.CONNECTOR_OUTCOME),
                RouteParam("reason", RouteParamType.NON_EMPTY),
            ),
            needsLogin = true,
            ownerModule = ":feature:connectors",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val ConnectorDirectory = FluxRoute(
            pattern = "me/connectors/directory",
            needsLogin = true,
            ownerModule = ":feature:connectors",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val ConnectorDetail = FluxRoute(
            pattern = "me/connectors/{connectorId}",
            params = listOf(RouteParam("connectorId", RouteParamType.CONNECTOR_ID)),
            needsLogin = true,
            ownerModule = ":feature:connectors",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val ConnectorCustomEdit = FluxRoute(
            pattern = "me/connectors/custom/edit?connectorId={connectorId}",
            params = listOf(RouteParam("connectorId", RouteParamType.CONNECTOR_ID)),
            needsLogin = true,
            ownerModule = ":feature:connectors",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Keys = FluxRoute(
            pattern = "me/keys",
            needsLogin = true,
            ownerModule = ":feature:keys",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val KeyNew = FluxRoute(
            pattern = "me/keys/new?provider={provider}",
            params = listOf(RouteParam("provider", RouteParamType.KEY_PROVIDER)),
            needsLogin = true,
            ownerModule = ":feature:keys",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val KeyDetail = FluxRoute(
            pattern = "me/keys/{keyId}",
            params = listOf(RouteParam("keyId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:keys",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val KeyRemove = FluxRoute(
            pattern = "me/keys/{keyId}/remove",
            params = listOf(RouteParam("keyId", RouteParamType.UUID)),
            needsLogin = true,
            ownerModule = ":feature:keys",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Notifications = FluxRoute(
            pattern = "me/notifications",
            needsLogin = true,
            ownerModule = ":feature:notifications",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Notification = FluxRoute(
            pattern = "me/notifications/{itemId}",
            params = listOf(RouteParam("itemId", RouteParamType.OPAQUE_ID)),
            needsLogin = true,
            ownerModule = ":feature:notifications",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val NotificationSettings = FluxRoute(
            pattern = "me/notifications/settings",
            needsLogin = false,
            ownerModule = ":feature:notifications",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Appearance = FluxRoute(
            pattern = "me/appearance",
            needsLogin = false,
            ownerModule = ":feature:me",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Security = FluxRoute(
            pattern = "me/security",
            needsLogin = true,
            ownerModule = ":feature:auth",
            source = "00 §4.3；ENGINEERING §5.1.2（账号安全归 :feature:auth）",
            tab = FluxTab.ME,
        )
        val SecurityPassword = FluxRoute(
            pattern = "me/security/password",
            needsLogin = true,
            ownerModule = ":feature:auth",
            source = "00 §4.3；ENGINEERING §5.5.1（入口受开关隐藏）",
            tab = FluxTab.ME,
        )
        val SecurityLogout = FluxRoute(
            pattern = "me/security/logout",
            needsLogin = true,
            ownerModule = ":feature:auth",
            source = "00 §4.3",
            tab = FluxTab.ME,
        )
        val Skills = FluxRoute(
            pattern = "me/skills",
            needsLogin = true,
            ownerModule = ":feature:skills",
            source = "ENGINEERING §5.5.1（C8 裁定，FE-21）",
            tab = FluxTab.ME,
        )
        val Skill = FluxRoute(
            pattern = "me/skills/{skillId}",
            params = listOf(RouteParam("skillId", RouteParamType.OPAQUE_ID)),
            needsLogin = true,
            ownerModule = ":feature:skills",
            source = "ENGINEERING §5.5.1（C8 裁定，FE-21）",
            tab = FluxTab.ME,
        )
        val Input = FluxRoute(
            pattern = "me/input",
            needsLogin = true,
            ownerModule = ":feature:me",
            source = "ENGINEERING §5.5.1（「输入与语音」裁定）",
            tab = FluxTab.ME,
        )
    }

    /** 全部已登记路由（51 条：00 第 4 节 48 条 + 本次新增 3 条）。 */
    val all: List<FluxRoute> = listOf(
        Auth.Login,
        Auth.Register,
        Auth.VerifyEmail,
        Auth.Forgot,
        Auth.Reset,
        Chat.Home,
        Chat.ThreadNew,
        Chat.Thread,
        Assistant.Main,
        Assistant.Project,
        Assistant.ProjectHistory,
        Assistant.ProjectNew,
        Assistant.ProjectNewConfirm,
        Create.Home,
        Create.Doc,
        Create.DocEdit,
        Create.Design,
        Create.DesignEdit,
        Create.Page,
        Create.PageEdit,
        Organize.Receive,
        Organize.Generate,
        Organize.Progress,
        Browser.Root,
        Browser.Extract,
        Browser.ExtractResult,
        Me.Home,
        Me.Subscriptions,
        Me.Subscription,
        Me.Gemini,
        Me.Connectors,
        Me.GitHub,
        Me.GitHubWaiting,
        Me.GitHubResult,
        Me.ConnectorDirectory,
        Me.ConnectorDetail,
        Me.ConnectorCustomEdit,
        Me.Keys,
        Me.KeyNew,
        Me.KeyDetail,
        Me.KeyRemove,
        Me.Notifications,
        Me.Notification,
        Me.NotificationSettings,
        Me.Appearance,
        Me.Security,
        Me.SecurityPassword,
        Me.SecurityLogout,
        Me.Skills,
        Me.Skill,
        Me.Input,
    )

    /** 三个一级页；底栏只在这里显示。 */
    val topLevel: List<FluxRoute> = listOf(Chat.Home, Create.Home, Me.Home)

    /** 每个 Tab 的全部路由，顺序与 [all] 一致。 */
    val byTab: Map<FluxTab, List<FluxRoute>> = all.groupBy { it.tab }

    /** 所有拥有模块。 */
    val ownerModules: Set<String> = all.map { it.ownerModule }.toSet()

    /**
     * 路径匹配顺序：静态路由优先于带参数路由，段数多的优先。
     *
     * 这样 `me/notifications/settings`、`me/connectors/github`、
     * `assistant/project/new` 不会被各自的 `{id}` 路由抢先匹配。
     */
    val matchingOrder: List<FluxRoute> = all.sortedWith(
        compareBy<FluxRoute> { route -> route.params.count { route.isRequired(it.name) } }
            .thenByDescending { route -> route.pathPattern.split('/').size },
    )

    /**
     * 把一个具体路径匹配到已登记路由，并逐段校验参数类型。
     *
     * 只做纯字符串匹配，不解析查询串；匹配失败返回 null。
     */
    fun matchPath(path: String): RouteMatch? {
        val candidate = path.trim().removePrefix("/").substringBefore('?').substringBefore('#')
        if (candidate.isEmpty()) return null

        for (route in matchingOrder) {
            val patternSegments = route.pathPattern.split('/')
            val actualSegments = candidate.split('/')
            if (patternSegments.size != actualSegments.size) continue

            val args = linkedMapOf<String, String>()
            var matched = true
            for (index in patternSegments.indices) {
                val patternSegment = patternSegments[index]
                val actualSegment = actualSegments[index]
                if (patternSegment.startsWith("{") && patternSegment.endsWith("}")) {
                    val name = patternSegment.substring(1, patternSegment.length - 1)
                    val type = route.param(name)?.type ?: RouteParamType.NON_EMPTY
                    if (!type.isValid(actualSegment)) {
                        matched = false
                        break
                    }
                    args[name] = actualSegment
                } else if (patternSegment != actualSegment) {
                    matched = false
                    break
                }
            }
            if (matched) return RouteMatch(route, args)
        }
        return null
    }

    /** 按路由名（可含 `{param}` 占位符）查找。 */
    fun findByPattern(pattern: String): FluxRoute? = all.firstOrNull { it.pattern == pattern }

    /** 按不含查询串的路由名查找。 */
    fun findByRouteName(routeName: String): FluxRoute? =
        all.firstOrNull { it.routeName == routeName }
}
