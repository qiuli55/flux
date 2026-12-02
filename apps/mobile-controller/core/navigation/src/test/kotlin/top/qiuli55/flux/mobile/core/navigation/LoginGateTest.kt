package top.qiuli55.flux.mobile.core.navigation

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LoginGateTest {

    private val taskId = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"

    @Test
    fun acceptsRegisteredInternalRoutes() {
        assertEquals("chat/home", LoginGate.sanitizeNext("chat/home"))
        assertEquals("create/home", LoginGate.sanitizeNext("create/home"))
        assertEquals("me/home", LoginGate.sanitizeNext("me/home"))
        assertEquals("chat/thread/$taskId", LoginGate.sanitizeNext("chat/thread/$taskId"))
        assertEquals(
            "create/design/poster-2026",
            LoginGate.sanitizeNext("create/design/poster-2026"),
        )
        assertEquals("me/notifications/settings", LoginGate.sanitizeNext("me/notifications/settings"))
        assertTrue(LoginGate.isAllowedNext("me/home"))
        assertTrue(LoginGate.isAllowedNext("chat/thread/$taskId"))
    }

    @Test
    fun rejectsExternalAndMaliciousInput() {
        val malicious = listOf(
            null,
            "",
            "   ",
            "https://evil.example/chat/home",
            "http://evil.example",
            "javascript:alert(1)",
            "intent://evil#Intent;end",
            "//evil.example/chat/home",
            "/chat/home",
            "\\chat\\home",
            "chat/home?next=https://evil.example",
            "chat/home#fragment",
            "chat/thread/../../me/home",
            "chat/thread/..%2F..%2Fme/home",
            "chat/thread/not-a-uuid",
            "chat/thread/{taskId}",
            "create/design/BAD_ID",
            "unknown/route",
            "auth/login",
            "flux://chat/thread/$taskId",
        )
        malicious.forEach { raw ->
            assertEquals(
                "应回落到 chat/home：$raw",
                LoginGate.DEFAULT_NEXT,
                LoginGate.sanitizeNext(raw),
            )
        }
        assertFalse(LoginGate.isAllowedNext("https://evil.example"))
    }

    @Test
    fun trimsWhitespaceAroundValidRoute() {
        assertEquals("chat/home", LoginGate.sanitizeNext("  chat/home  "))
    }

    @Test
    fun loginRouteCarriesSanitizedNext() {
        assertEquals(
            "auth/login?next=chat%2Fhome",
            LoginGate.loginRouteFor(FluxRoutes.Chat.Home),
        )
        assertEquals(
            "auth/login?next=chat%2Fthread%2F$taskId",
            LoginGate.loginRouteFor(FluxRoutes.Chat.Thread, mapOf("taskId" to taskId)),
        )
        // 参数不合法时不带 next，避免把坏参数带进登录流程。
        assertEquals(
            "auth/login",
            LoginGate.loginRouteFor(FluxRoutes.Chat.Thread, mapOf("taskId" to "not-a-uuid")),
        )
    }
}
