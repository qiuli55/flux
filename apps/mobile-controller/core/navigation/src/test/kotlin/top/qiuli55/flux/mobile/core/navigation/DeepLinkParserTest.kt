package top.qiuli55.flux.mobile.core.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class DeepLinkParserTest {

    private val parser = DeepLinkParser()
    private val taskId = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
    private val keyId = "8c7e6d5a-4b3c-4d2e-9f10-112233445566"

    @Test
    fun authAndConnectorCallbacksAreDelegatedNotExecuted() {
        assertEquals(
            DeepLinkResult.Delegate("auth", mapOf("code" to "login-code")),
            parser.parse("flux://auth?code=login-code"),
        )
        assertEquals(
            DeepLinkResult.Delegate(
                "github-link",
                mapOf("code" to "gh-code", "state" to "gh-state"),
            ),
            parser.parse("flux://github-link?code=gh-code&state=gh-state"),
        )
        assertEquals(
            DeepLinkResult.Delegate(
                "connector-link",
                mapOf("code" to "c-code", "state" to "c-state"),
            ),
            parser.parse("flux://connector-link?code=c-code&state=c-state"),
        )
    }

    @Test
    fun chatThreadDeepLinkRequiresUuid() {
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Chat.Thread, mapOf("taskId" to taskId)),
            parser.parse("flux://chat/thread/$taskId"),
        )
        assertContentMissing(
            parser.parse("flux://chat/thread/not-a-uuid"),
            FluxRoutes.Chat.Home,
        )
        assertContentMissing(
            parser.parse("flux://chat/thread/../../me/home"),
            FluxRoutes.Chat.Home,
        )
    }

    @Test
    fun assistantDeepLinks() {
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Assistant.Main),
            parser.parse("flux://assistant"),
        )
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Assistant.Project, mapOf("paId" to "pa-1")),
            parser.parse("flux://assistant/project/pa-1"),
        )
        assertContentMissing(
            parser.parse("flux://assistant/project/bad%20id"),
            FluxRoutes.Chat.Home,
        )
    }

    @Test
    fun createDeepLinksMapTypeToRoute() {
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Create.Doc, mapOf("artifactId" to taskId)),
            parser.parse("flux://create/doc/$taskId"),
        )
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Create.Design, mapOf("designId" to "poster-2026")),
            parser.parse("flux://create/design/poster-2026"),
        )
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Create.Page, mapOf("artifactId" to taskId)),
            parser.parse("flux://create/page/$taskId"),
        )
        assertContentMissing(
            parser.parse("flux://create/group/$taskId"),
            FluxRoutes.Create.Home,
        )
        assertContentMissing(
            parser.parse("flux://create/doc/not-a-uuid"),
            FluxRoutes.Create.Home,
        )
    }

    @Test
    fun meDeepLinks() {
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Me.Notification, mapOf("itemId" to "item-1")),
            parser.parse("flux://notifications/item-1"),
        )
        assertEquals(
            DeepLinkResult.Route(
                FluxRoutes.Me.ConnectorDetail,
                mapOf("connectorId" to "github"),
            ),
            parser.parse("flux://connectors/github"),
        )
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Me.KeyDetail, mapOf("keyId" to keyId)),
            parser.parse("flux://keys/$keyId"),
        )
        assertContentMissing(parser.parse("flux://notifications"), FluxRoutes.Me.Home)
        assertContentMissing(parser.parse("flux://connectors/Bad!"), FluxRoutes.Me.Home)
        assertContentMissing(parser.parse("flux://keys/not-a-uuid"), FluxRoutes.Me.Home)
    }

    @Test
    fun browserDeepLinkOnlyAcceptsHttpAndHttps() {
        assertEquals(
            DeepLinkResult.Route(
                FluxRoutes.Browser.Root,
                mapOf(
                    "url" to "https://example.com/article?id=1",
                    "origin" to "chat/home",
                ),
            ),
            parser.parse("flux://browser?url=https%3A%2F%2Fexample.com%2Farticle%3Fid%3D1"),
        )
        assertEquals(
            DeepLinkResult.Route(
                FluxRoutes.Browser.Root,
                mapOf("url" to "http://example.com", "origin" to "chat/home"),
            ),
            parser.parse("flux://browser?url=http%3A%2F%2Fexample.com"),
        )
        assertContentMissing(
            parser.parse("flux://browser?url=javascript%3Aalert(1)"),
            FluxRoutes.Chat.Home,
        )
        assertContentMissing(
            parser.parse("flux://browser?url=file%3A%2F%2F%2Fetc%2Fpasswd"),
            FluxRoutes.Chat.Home,
        )
        assertContentMissing(parser.parse("flux://browser"), FluxRoutes.Chat.Home)
    }

    @Test
    fun deletedMailDeepLinksAreUnsupported() {
        assertUnsupported(parser.parse("https://flux.qiuli55.top/app/reset?token=secret"))
        assertUnsupported(parser.parse("https://flux.qiuli55.top/app/verify?code=123456"))
    }

    @Test
    fun unknownOrMalformedDeepLinksAreUnsupported() {
        assertUnsupported(parser.parse("https://example.com/"))
        assertUnsupported(parser.parse("flux://unknown"))
        assertUnsupported(parser.parse("flux://"))
        assertUnsupported(parser.parse("not a uri"))
        assertUnsupported(parser.parse("mailto:someone@example.com"))
        assertUnsupported(parser.parse(""))
    }

    @Test
    fun schemeIsCaseInsensitive() {
        assertEquals(
            DeepLinkResult.Route(FluxRoutes.Chat.Thread, mapOf("taskId" to taskId)),
            parser.parse("FLUX://chat/thread/$taskId"),
        )
    }

    @Test
    fun callbacksWithoutRequiredParamsAreMissing() {
        assertContentMissing(parser.parse("flux://auth"), FluxRoutes.Chat.Home)
        assertContentMissing(parser.parse("flux://github-link?code=x"), FluxRoutes.Me.Connectors)
        assertContentMissing(parser.parse("flux://connector-link?state=x"), FluxRoutes.Me.Connectors)
    }

    @Test
    fun handlerRegistryResolvesRegisteredHandlers() {
        val handler = object : DeepLinkHandler {
            override val key: String = "github-link"
            override fun resolve(params: Map<String, String>): DeepLinkResult =
                DeepLinkResult.Route(
                    FluxRoutes.Me.GitHubWaiting,
                    mapOf("state" to params.getValue("state")),
                )
        }
        val registry = DeepLinkHandlerRegistry(listOf(handler))
        assertSame(handler, registry.find("github-link"))
        assertNull(registry.find("connector-link"))
        assertEquals(
            DeepLinkResult.Route(
                FluxRoutes.Me.GitHubWaiting,
                mapOf("state" to "s1"),
            ),
            registry.resolve("github-link", mapOf("state" to "s1")),
        )
    }

    @Test
    fun duplicateHandlerKeyFailsFast() {
        val first = object : DeepLinkHandler {
            override val key: String = "github-link"
            override fun resolve(params: Map<String, String>) = DeepLinkResult.Unsupported("x")
        }
        val second = object : DeepLinkHandler {
            override val key: String = "github-link"
            override fun resolve(params: Map<String, String>) = DeepLinkResult.Unsupported("y")
        }
        try {
            DeepLinkHandlerRegistry(listOf(first, second))
            fail("应当拒绝重复 key")
        } catch (_: IllegalArgumentException) {
            // expected
        }
    }

    private fun assertContentMissing(result: DeepLinkResult, fallback: FluxRoute) {
        assertTrue("实际结果：$result", result is DeepLinkResult.ContentMissing)
        result as DeepLinkResult.ContentMissing
        assertEquals(fallback, result.fallback)
    }

    private fun assertUnsupported(result: DeepLinkResult) {
        assertTrue("实际结果：$result", result is DeepLinkResult.Unsupported)
    }
}
