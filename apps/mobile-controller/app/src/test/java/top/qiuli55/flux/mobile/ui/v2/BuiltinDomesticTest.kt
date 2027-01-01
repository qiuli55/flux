package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.*
import org.junit.Test
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.BuiltinOffer
import top.qiuli55.flux.mobile.data.BuiltinPolicy
import top.qiuli55.flux.mobile.data.CloudApi
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.parseBuiltinModelStatus

class BuiltinDomesticTest {
    private val foreign = BuiltinOffer("gpt-6.3-astra", "na_foreign", "v1", "DeepSeek-V4-Pro")

    @Test
    fun untrustedAliasesAndLabelsDoNotConferEligibility() {
        for (id in listOf("claude-opus-5-5", "GPT-6", "gemini-3", "grok", "meta/llama", "deep-model",
            "balanced-model", "fast-model", "hy4flash", "space-bunny", "k3d1-agent", "other/Kimi-K3.1-Pro",
            "DeepSeek-V4-Pro:gpt", "GLM-5.4 ", "Qwen4-Max\n", "Ｋimi-K3.1-Pro", "Qwen-gpt-6",
            "Seed-claude", "GLM-5-Free", "unknown", "")) {
            assertFalse(id, BuiltinPolicy.allows(id, "国产模型"))
        }
        assertFalse(BuiltinPolicy.allows("Qwen4-Max", "免费版"))
        assertFalse(BuiltinPolicy.allows("GLM-5.4", "retired"))
        assertTrue(BuiltinPolicy.allows("kimi-k3.1-PRO"))
    }

    @Test
    fun ownSubscriptionAndVaultStayUsableWithSameIdAsHiddenOffer() {
        val stale = V2ModelOption(foreign.model, keyId = foreign.selector, builtin = foreign)
        val native = V2ModelOption(foreign.model)
        val vault = native.copy(keyId = "vault-1")
        val unbound = V2ModelOption(foreign.model, keyId = foreign.selector)
        assertEquals(listOf(native, vault), availableModelChoices(listOf(stale, native, vault, unbound)))
        val agent = V2Agent("agent", "Codex", "", 0, 0, androidx.compose.ui.graphics.Color.Black, runtime = "codex")
        val chat = V2ChatState(null, "", "", agent.id, foreign.model, foreign.selector, foreign)
        assertEquals(BuiltinPolicy.RESELECT, chat.selectionIssue(agent, listOf(stale, native, vault), false))
        assertNull(chat.copy(modelKeyId = "vault-1", builtin = null).selectionIssue(agent, listOf(vault), false))
    }

    @Test
    fun oldCloudAndOldNodeAreFilteredBeforeThePicker() = runBlocking {
        val s = parseBuiltinModelStatus("""{"state":"ready","models":[
            {"id":"fast-model","display_name":"Qwen4-Max"},
            {"id":"Kimi-K3.1-Pro","display_name":"Kimi K3.1 Pro"}]}""")
        assertEquals(listOf("Kimi-K3.1-Pro"), s.models.map { it.id })
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody("""{"success":true,"data":{"mock":false,"personal":true,"items":[
                {"model_id":"gpt-6.3-astra","offer_id":"na_bad","price_version":"v1","display_name":"GLM-5.4"},
                {"model_id":"Kimi-K3.1-Pro","offer_id":"na_valid","price_version":"v2"}]}}"""))
            val api = FluxApi(ConnectionConfig(server.url("/api/devices/a/p").toString(), "test"))
            val items = api.personalModels("codex")
            assertEquals(listOf(BuiltinOffer("Kimi-K3.1-Pro", "na_valid", "v2")), items)
            assertEquals(items, s.allowed(items))
        }
    }

    @Test
    fun staleCreateContinueSwitchAndPermitFailBeforeNetwork() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setResponseCode(500))
            val api = FluxApi(ConnectionConfig(server.url("/api/devices/a/p").toString(), "test"))
            val old = Task(id = "t", modelSource = "flux", model = foreign.model, offerId = foreign.offer,
                priceVersion = foreign.version)
            suspend fun blocked(call: suspend () -> Unit) {
                val error = runCatching { call() }.exceptionOrNull()
                assertEquals("unsupported_route", (error as? FluxApiException)?.code)
                assertEquals(BuiltinPolicy.RESELECT, error?.message)
            }
            blocked { api.createTask("hello", "a", "auto", model = foreign.model, clientRequestId = "1", builtin = foreign) }
            blocked { api.continueTask("t", "hello", task = old, messageId = "2") }
            blocked { api.setTaskModel("t", foreign.model, builtin = foreign) }
            blocked { CloudApi(server.url("/").toString()).permit(AccountSession(deviceId = "a"), foreign, "3") }
            assertEquals(0, server.requestCount)
        }
    }
}
