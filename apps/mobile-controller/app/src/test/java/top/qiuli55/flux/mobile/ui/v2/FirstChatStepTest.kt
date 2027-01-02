package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.ui.graphics.Color
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import top.qiuli55.flux.mobile.data.Task

class FirstChatStepTest {
    private val workspace = V2AppState(boot = V2Boot.READY, conversationsLoaded = true)
    private val ready = V2Agent("one", "Flux", "", 0, 0, Color.Black, sdkReady = true)

    @Test fun existingLoadingAndErrorScreensHaveNoTutorial() {
        assertNull(workspace.copy(boot = V2Boot.DEVICES).firstChatStep())
        assertNull(workspace.copy(boot = V2Boot.LOGIN).firstChatStep())
        assertNull(workspace.copy(tasks = listOf(Task(id = "existing"))).firstChatStep())
        assertNull(workspace.copy(refreshing = true).firstChatStep())
        assertNull(workspace.copy(conversationsLoaded = false).firstChatStep())
        assertNull(workspace.copy(conversationsError = "offline").firstChatStep())
        assertNull(workspace.copy(agentsLoading = true).firstChatStep())
    }

    @Test fun showOnlyTheNextUsableAction() {
        assertEquals(FirstChatStep.Connect, workspace.firstChatStep())
        assertEquals(FirstChatStep.Connect, workspace.copy(agents = listOf(ready.copy(sdkReady = false))).firstChatStep())
        assertEquals(FirstChatStep.Connect, workspace.copy(agents = listOf(ready.copy(runtime = "kiro"))).firstChatStep())
        assertEquals(FirstChatStep.Retry, workspace.copy(agentsError = "offline").firstChatStep())
        val available = workspace.copy(agents = listOf(ready))
        assertEquals(FirstChatStep.Start, available.firstChatStep())
        assertEquals(FirstChatStep.Start, available.copy(agentsError = "cached").firstChatStep())
    }
}
