package top.qiuli55.flux.mobile.core.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class FeatureRegistryTest {

    @Test
    fun completeRegistryPasses() {
        val registry = FeatureRegistry(completeFakeEntries())
        assertEquals(":feature:chat-thread", registry.ownerOf(FluxRoutes.Chat.Thread.pattern))
        assertEquals(":feature:skills", registry.ownerOf(FluxRoutes.Me.Skills.pattern))
        assertNotNull(registry.entryOf(":feature:assistant"))
        assertEquals(FluxRoutes.all.size, registry.ownerByRoute.size)
    }

    @Test
    fun missingOwnerFails() {
        val entries = completeFakeEntries().toMutableList()
        val chatThread = entries.first { entry ->
            entry.routes.any { it.ownerModule == ":feature:chat-thread" }
        }
        entries.remove(chatThread)
        val error = assertFails {
            FeatureRegistry(entries)
        }
        assertTrue(error.message.orEmpty().contains("没有拥有模块"))
    }

    @Test
    fun duplicateOwnerFails() {
        val entries = completeFakeEntries()
        val first = entries.first()
        val duplicated = FakeFeatureEntry(first.routes)
        val error = assertFails {
            FeatureRegistry(entries + duplicated)
        }
        assertTrue(error.message.orEmpty().contains("被多个模块拥有"))
    }

    @Test
    fun unregisteredRouteFails() {
        val entries = completeFakeEntries().toMutableList()
        val unknown = FluxRoute(
            pattern = "group/list",
            needsLogin = true,
            ownerModule = ":feature:chat-home",
            source = "test",
            tab = FluxTab.CHAT,
        )
        val chatHome = entries.first { entry ->
            entry.routes.any { it.ownerModule == ":feature:chat-home" }
        }
        entries.remove(chatHome)
        entries += FakeFeatureEntry(chatHome.routes + unknown)
        // group/list 未在 FluxRoutes 中登记。
        val error = assertFails { FeatureRegistry(entries) }
        assertTrue(error.message.orEmpty().contains("未在 FluxRoutes 中登记"))
    }

    @Test
    fun secondEntryForSameModuleFails() {
        val entries = completeFakeEntries().toMutableList()
        val chatThread = entries.first { entry ->
            entry.routes.any { it.ownerModule == ":feature:chat-thread" }
        }
        entries.remove(chatThread)
        val routes = chatThread.routes.toList()
        entries += FakeFeatureEntry(setOf(routes[0]))
        entries += FakeFeatureEntry(setOf(routes[1]))
        val error = assertFails { FeatureRegistry(entries) }
        assertTrue(error.message.orEmpty().contains("FeatureEntry"))
    }

    @Test
    fun singleEntryCannotClaimTwoModules() {
        val entries = completeFakeEntries().toMutableList()
        val chatHome = entries.first { entry ->
            entry.routes.any { it.ownerModule == ":feature:chat-home" }
        }
        val chatThread = entries.first { entry ->
            entry.routes.any { it.ownerModule == ":feature:chat-thread" }
        }
        entries.remove(chatHome)
        entries.remove(chatThread)
        entries += FakeFeatureEntry(chatHome.routes + chatThread.routes)
        val error = assertFails { FeatureRegistry(entries) }
        assertTrue(error.message.orEmpty().contains("多个模块的路由"))
    }

    @Test
    fun duplicateDeepLinkHandlerKeyFails() {
        val handler = object : DeepLinkHandler {
            override val key: String = "github-link"
            override fun resolve(params: Map<String, String>): DeepLinkResult =
                DeepLinkResult.Unsupported("test")
        }
        val entries = completeFakeEntries() + listOf(
            FakeFeatureEntry(emptySet(), listOf(handler)),
            FakeFeatureEntry(emptySet(), listOf(handler)),
        )
        val error = assertFails { FeatureRegistry(entries) }
        assertTrue(error.message.orEmpty().contains("深链处理函数"))
    }

    private fun assertFails(block: () -> Unit): IllegalArgumentException {
        try {
            block()
            fail("应当抛出 IllegalArgumentException")
            error("unreachable")
        } catch (error: IllegalArgumentException) {
            return error
        }
    }
}
