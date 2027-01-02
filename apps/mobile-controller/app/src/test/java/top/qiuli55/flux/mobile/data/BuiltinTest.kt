package top.qiuli55.flux.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class BuiltinTest {
    @Test
    fun `parseBuiltinModelStatus keeps usage_records distinct from refresh and requires https`() {
        val status = parseBuiltinModelStatus(
            """
            {
              "state": "ready",
              "balance_minor": 1200,
              "currency": "CNY",
              "observed_at": "2026-12-22T08:00:00Z",
              "models": [{"id": "glm-5", "display_name": "GLM-5"}],
              "available_actions": ["recharge", "refresh", "usage_records"],
              "action_links": {
                "recharge": "https://flux.example/topup",
                "usage_records": "https://flux.example/usage"
              }
            }
            """.trimIndent(),
        )

        assertEquals(listOf("top_up", "refresh", "usage_records"), status.availableActions)
        assertTrue(status.canRefresh)
        assertEquals("https://flux.example/topup", status.rechargeUrl)
        assertEquals("https://flux.example/usage", status.usageRecordsUrl)
    }

    @Test
    fun `validActionUrl rejects non-https action links`() {
        val status = parseBuiltinModelStatus(
            """
            {
              "state": "ready",
              "available_actions": ["top_up", "usage_records"],
              "action_links": {
                "top_up": "http://flux.example/topup",
                "usage_records": "http://flux.example/usage"
              }
            }
            """.trimIndent(),
        )

        assertNull(status.rechargeUrl)
        assertNull(status.usageRecordsUrl)
    }
}
