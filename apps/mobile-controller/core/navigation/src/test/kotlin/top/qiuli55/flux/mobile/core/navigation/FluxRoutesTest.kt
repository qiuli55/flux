package top.qiuli55.flux.mobile.core.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FluxRoutesTest {

    private val validTaskId = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
    private val validKeyId = "8c7e6d5a-4b3c-4d2e-9f10-112233445566"

    @Test
    fun routeCountMatchesSpecAndRulings() {
        // 00 第 4 节 48 条 + 本次新增 me/skills、me/skills/{skillId}、me/input。
        assertEquals(51, FluxRoutes.all.size)
        assertEquals(51, FluxRoutes.all.map { it.pattern }.distinct().size)
        assertEquals(51, FluxRoutes.all.map { it.routeName }.distinct().size)
    }

    @Test
    fun routeCountByTab() {
        assertEquals(8, FluxRoutes.byTab.getValue(FluxTab.CHAT).size)
        assertEquals(10, FluxRoutes.byTab.getValue(FluxTab.CREATE).size)
        assertEquals(3, FluxRoutes.byTab.getValue(FluxTab.BROWSER).size)
        assertEquals(25, FluxRoutes.byTab.getValue(FluxTab.ME).size)
        assertEquals(5, FluxRoutes.byTab.getValue(FluxTab.AUTH).size)
    }

    @Test
    fun onlyThreeTopLevelPagesShowBottomBar() {
        assertEquals(3, FluxRoutes.topLevel.size)
        val withBottomBar = FluxRoutes.all.filter { it.showsBottomBar }
        assertEquals(FluxRoutes.topLevel.toSet(), withBottomBar.toSet())
        assertEquals(
            setOf("chat/home", "create/home", "me/home"),
            withBottomBar.map { it.routeName }.toSet(),
        )
    }

    @Test
    fun forbiddenRoutesDoNotExist() {
        val forbiddenSegment = Regex("(^|/)(group|groups|terminal|terminals|changes|diff|run|billing|memory)(/|$)")
        FluxRoutes.all.forEach { route ->
            assertFalse(
                "禁止的路由出现：${route.pattern}",
                forbiddenSegment.containsMatchIn(route.routeName),
            )
        }
    }

    @Test
    fun newAndAdjustedRoutesExist() {
        assertEquals(":feature:skills", FluxRoutes.Me.Skills.ownerModule)
        assertEquals(":feature:skills", FluxRoutes.Me.Skill.ownerModule)
        assertEquals("me/input", FluxRoutes.Me.Input.routeName)
        assertEquals(":feature:me", FluxRoutes.Me.Input.ownerModule)

        // auth/reset 只接受邮箱 + 验证码，不接受 token。
        assertEquals(
            setOf("email", "code"),
            FluxRoutes.Auth.Reset.params.map { it.name }.toSet(),
        )
        assertNull(FluxRoutes.Auth.Reset.param("token"))
        assertEquals("auth/verify-email", FluxRoutes.Auth.VerifyEmail.routeName)
        assertEquals(
            setOf("email"),
            FluxRoutes.Auth.VerifyEmail.params.map { it.name }.toSet(),
        )
    }

    @Test
    fun ownerModulesAreStable() {
        assertEquals(
            setOf(
                ":feature:auth",
                ":feature:chat-home",
                ":feature:chat-thread",
                ":feature:assistant",
                ":feature:create",
                ":feature:create-design",
                ":feature:create-page",
                ":feature:organize",
                ":feature:browser",
                ":feature:me",
                ":feature:connectors",
                ":feature:keys",
                ":feature:skills",
                ":feature:notifications",
            ),
            FluxRoutes.ownerModules,
        )
        FluxRoutes.all.forEach { assertTrue(it.ownerModule.startsWith(":feature:")) }
    }

    @Test
    fun designIdValidationUsesSpecRegex() {
        assertEquals(
            "create/design/poster-2026",
            FluxRoutes.Create.Design.buildPath(mapOf("designId" to "poster-2026")),
        )
        assertTrue(RouteParamType.DESIGN_ID.isValid("a"))
        assertTrue(RouteParamType.DESIGN_ID.isValid("poster-2026"))
        assertFalse(RouteParamType.DESIGN_ID.isValid("Poster"))
        assertFalse(RouteParamType.DESIGN_ID.isValid("-poster"))
        assertFalse(RouteParamType.DESIGN_ID.isValid("a".repeat(65)))
    }

    @Test
    fun uuidValidationIsStrict() {
        assertTrue(RouteParamType.UUID.isValid(validTaskId))
        assertTrue(RouteParamType.UUID.isValid(validTaskId.uppercase()))
        assertFalse(RouteParamType.UUID.isValid("not-a-uuid"))
        assertFalse(RouteParamType.UUID.isValid("$validTaskId/../me/home"))
        assertFalse(RouteParamType.UUID.isValid("{$validTaskId}"))
    }

    @Test
    fun matchPathPrefersStaticRoutes() {
        assertEquals(FluxRoutes.Me.NotificationSettings, FluxRoutes.matchPath("me/notifications/settings")?.route)
        assertEquals(FluxRoutes.Me.Notification, FluxRoutes.matchPath("me/notifications/item-1")?.route)
        assertEquals(FluxRoutes.Me.GitHub, FluxRoutes.matchPath("me/connectors/github")?.route)
        assertEquals(FluxRoutes.Me.ConnectorDirectory, FluxRoutes.matchPath("me/connectors/directory")?.route)
        assertEquals(
            FluxRoutes.Me.ConnectorDetail,
            FluxRoutes.matchPath("me/connectors/notion")?.route,
        )
        assertEquals(FluxRoutes.Me.KeyNew, FluxRoutes.matchPath("me/keys/new")?.route)
        assertEquals(FluxRoutes.Me.Gemini, FluxRoutes.matchPath("me/subscriptions/gemini")?.route)
        assertEquals(
            FluxRoutes.Me.Subscription,
            FluxRoutes.matchPath("me/subscriptions/chatgpt")?.route,
        )
        assertEquals(FluxRoutes.Assistant.ProjectNew, FluxRoutes.matchPath("assistant/project/new")?.route)
    }

    @Test
    fun matchPathExtractsValidatedParams() {
        val thread = FluxRoutes.matchPath("chat/thread/$validTaskId")
        assertEquals(FluxRoutes.Chat.Thread, thread?.route)
        assertEquals(mapOf("taskId" to validTaskId), thread?.args)

        val design = FluxRoutes.matchPath("create/design/poster-2026")
        assertEquals(FluxRoutes.Create.Design, design?.route)
        assertEquals(mapOf("designId" to "poster-2026"), design?.args)

        val key = FluxRoutes.matchPath("me/keys/$validKeyId")
        assertEquals(FluxRoutes.Me.KeyDetail, key?.route)
        assertEquals(mapOf("keyId" to validKeyId), key?.args)
    }

    @Test
    fun matchPathRejectsInvalidParams() {
        assertNull(FluxRoutes.matchPath("chat/thread/not-a-uuid"))
        assertNull(FluxRoutes.matchPath("create/design/BAD_ID"))
        assertNull(FluxRoutes.matchPath("me/keys/not-a-uuid"))
        assertNull(FluxRoutes.matchPath("me/subscriptions/unknown"))
        assertNull(FluxRoutes.matchPath("unknown/route"))
        assertNull(FluxRoutes.matchPath(""))
    }

    @Test
    fun buildPathEncodesOptionalParamsAndRejectsIllegalValues() {
        assertEquals(
            "chat/thread/new",
            FluxRoutes.Chat.ThreadNew.buildPath(),
        )
        assertEquals(
            "chat/thread/new?agentId=$validTaskId",
            FluxRoutes.Chat.ThreadNew.buildPath(mapOf("agentId" to validTaskId)),
        )
        assertEquals(
            "create/home?filter=design",
            FluxRoutes.Create.Home.buildPath(mapOf("filter" to "design")),
        )
        assertTrue(
            runCatching {
                FluxRoutes.Create.Home.buildPath(mapOf("filter" to "group"))
            }.isFailure,
        )
        assertTrue(
            runCatching {
                FluxRoutes.Chat.Thread.buildPath(emptyMap())
            }.isFailure,
        )
        assertTrue(
            runCatching {
                FluxRoutes.Chat.Thread.buildPath(mapOf("taskId" to "javascript:alert(1)"))
            }.isFailure,
        )
        assertTrue(
            runCatching {
                FluxRoutes.Chat.Home.buildPath(mapOf("evil" to "x"))
            }.isFailure,
        )
    }

    @Test
    fun everyPatternPlaceholderIsDeclared() {
        val placeholder = Regex("\\{([A-Za-z][A-Za-z0-9]*)}")
        FluxRoutes.all.forEach { route ->
            val declared = route.params.map { it.name }.toSet()
            val placeholders = placeholder.findAll(route.pattern)
                .map { it.groupValues[1] }
                .toSet()
            assertEquals(
                "路由 ${route.pattern} 的占位符与参数声明不一致",
                placeholders,
                declared,
            )
        }
    }
}
