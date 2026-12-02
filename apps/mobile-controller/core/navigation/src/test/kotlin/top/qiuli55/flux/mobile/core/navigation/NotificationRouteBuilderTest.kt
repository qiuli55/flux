package top.qiuli55.flux.mobile.core.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationRouteBuilderTest {

    private val taskId = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
    private val keyId = "8c7e6d5a-4b3c-4d2e-9f10-112233445566"

    @Test
    fun chatNotificationBackStackStartsAtChatHome() {
        val result = NotificationRouteBuilder.build(NotificationType.CHAT_THREAD, taskId)
        val stack = assertReady(result)
        assertEquals(
            listOf("chat/home", "chat/thread/{taskId}"),
            stack.map { it.route.routeName },
        )
        assertEquals(mapOf("taskId" to taskId), stack.last().args)
    }

    @Test
    fun assistantNotifications() {
        assertEquals(
            listOf("chat/home", "assistant/main"),
            assertReady(NotificationRouteBuilder.build(NotificationType.ASSISTANT_MAIN))
                .map { it.route.routeName },
        )
        val project = assertReady(
            NotificationRouteBuilder.build(NotificationType.ASSISTANT_PROJECT, "pa-1"),
        )
        assertEquals(
            listOf("chat/home", "assistant/project/{paId}"),
            project.map { it.route.routeName },
        )
        assertEquals(mapOf("paId" to "pa-1"), project.last().args)
    }

    @Test
    fun createNotificationsStartAtCreateHome() {
        val doc = assertReady(NotificationRouteBuilder.build(NotificationType.CREATE_DOC, taskId))
        assertEquals(listOf("create/home", "create/doc/{artifactId}"), doc.map { it.route.routeName })
        assertEquals(mapOf("artifactId" to taskId), doc.last().args)

        val design = assertReady(
            NotificationRouteBuilder.build(NotificationType.CREATE_DESIGN, "poster-2026"),
        )
        assertEquals(
            listOf("create/home", "create/design/{designId}"),
            design.map { it.route.routeName },
        )

        val page = assertReady(NotificationRouteBuilder.build(NotificationType.CREATE_PAGE, taskId))
        assertEquals(listOf("create/home", "create/page/{artifactId}"), page.map { it.route.routeName })
    }

    @Test
    fun reminderBackStackIncludesNotificationList() {
        val stack = assertReady(NotificationRouteBuilder.build(NotificationType.REMINDER, "item-1"))
        assertEquals(
            listOf("me/home", "me/notifications", "me/notifications/{itemId}"),
            stack.map { it.route.routeName },
        )
        assertEquals(mapOf("itemId" to "item-1"), stack.last().args)
    }

    @Test
    fun connectorAndKeyBackStacksIncludeListPages() {
        val connector = assertReady(
            NotificationRouteBuilder.build(NotificationType.CONNECTOR, "github"),
        )
        assertEquals(
            listOf("me/home", "me/connectors", "me/connectors/{connectorId}"),
            connector.map { it.route.routeName },
        )
        assertEquals(mapOf("connectorId" to "github"), connector.last().args)

        val key = assertReady(NotificationRouteBuilder.build(NotificationType.KEY, keyId))
        assertEquals(
            listOf("me/home", "me/keys", "me/keys/{keyId}"),
            key.map { it.route.routeName },
        )
        assertEquals(mapOf("keyId" to keyId), key.last().args)
    }

    @Test
    fun invalidIdFallsBackToPrimaryPage() {
        val invalid = NotificationRouteBuilder.build(NotificationType.CHAT_THREAD, "not-a-uuid")
        assertTrue(invalid is NotificationRoute.Invalid)
        invalid as NotificationRoute.Invalid
        assertEquals("chat/home", invalid.fallback.route.routeName)
        assertEquals("not-a-uuid", invalid.id)

        val invalidKey = NotificationRouteBuilder.build(NotificationType.KEY, "bad")
        assertTrue(invalidKey is NotificationRoute.Invalid)
    }

    private fun assertReady(result: NotificationRoute): List<NotificationDestination> {
        assertTrue("实际结果：$result", result is NotificationRoute.Ready)
        return (result as NotificationRoute.Ready).backStack
    }
}
