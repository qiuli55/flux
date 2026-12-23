package top.qiuli55.flux.mobile.ui.v2

import org.junit.Assert.assertEquals
import org.junit.Test
import top.qiuli55.flux.mobile.data.Agent
import top.qiuli55.flux.mobile.data.AgentSpec

class V2AgentDisplayNameTest {

    @Test
    fun `display names remove only the agent suffix and simplify the builtin name`() {
        assertEquals("codex", agentDisplayName("codex-agent"))
        assertEquals("k3", agentDisplayName("K3-Agent"))
        assertEquals("flux", agentDisplayName("flux-builtin"))
        assertEquals("flux", agentDisplayName("Flux Agent"))
        assertEquals("agent", agentDisplayName("agent"))
        assertEquals("research-agent-primary", agentDisplayName("research-agent-primary"))
    }

    @Test
    fun `registry mapping keeps ids and models while normalizing visible names`() {
        val agents = listOf(
            Agent(
                id = "agent-uuid-1",
                spec = AgentSpec(name = "codex-agent", runtime = "codex", model = "gpt-6"),
            ),
            Agent(
                id = "agent-uuid-2",
                spec = AgentSpec(name = "flux-builtin", runtime = "dsh", model = "flux"),
            ),
        )

        val mapped = agents.toV2Agents(emptyList<top.qiuli55.flux.mobile.data.Task>())

        assertEquals(listOf("agent-uuid-1", "agent-uuid-2"), mapped.map { it.id })
        assertEquals(listOf("codex", "flux"), mapped.map { it.name })
        assertEquals(listOf("codex", "dsh"), mapped.map { it.runtime })
        assertEquals(listOf("gpt-6", "flux"), agents.map { agent -> agent.spec?.model })
    }
}
