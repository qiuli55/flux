package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.FluxApi

class PersonalModelsTest {
    @Test
    fun oneSourceForAllOffersAndNoImplicitMock() = runBlocking {
        MockWebServer().use { server ->
            val offers = (1..59).joinToString(",") {
                """{"model_id":"model-$it","offer_id":"na_$it","price_version":"v1"}"""
            }
            for (mock in listOf(false, true)) {
                server.enqueue(MockResponse().setBody(
                    """{"success":true,"data":{"personal":true,"mock":$mock,"items":[$offers]}}"""
                ))
            }
            val api = FluxApi(ConnectionConfig(server.url("/api/devices/device-a/p").toString(), "session"))
            val items = api.personalModels("codex")
            assertEquals("codex", server.takeRequest().requestUrl?.queryParameter("runtime"))
            assertEquals(59, items.size)
            assertEquals(1, items.map { it.selector }.distinct().size)
            val choices = items.map { V2ModelOption(it.model, keyId = it.selector, builtin = it) }
            assertEquals(60, availableModelChoices(choices + V2ModelOption("model-1")).size)
            assertTrue(api.personalModels("claude-code").isEmpty())
        }
    }
}
