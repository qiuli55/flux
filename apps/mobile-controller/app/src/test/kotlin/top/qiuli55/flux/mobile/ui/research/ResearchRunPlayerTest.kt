package top.qiuli55.flux.mobile.ui.research

import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** mock 时间线：并行任务、步骤、loading、答案和停止。 */
class ResearchRunPlayerTest {

    private fun fastSpec(): ResearchRunSpec = ResearchRunSpec(
        question = "Q?",
        splitLabel = "Split into 2 parallel tasks",
        tasks = listOf(
            ResearchTaskSpec(
                id = "alpha",
                title = "Alpha",
                finding = "Alpha done",
                durationMs = 80L,
                startAtMs = 5L,
                steps = listOf(
                    ResearchStepSpec("a1", "One", ResearchStepIcon.SEARCH, 10L),
                    ResearchStepSpec("a2", "Two", ResearchStepIcon.REVIEWS, 20L),
                    ResearchStepSpec("a3", "Three", ResearchStepIcon.TABLE, 30L),
                ),
            ),
            ResearchTaskSpec(
                id = "beta",
                title = "Beta",
                finding = "Beta done",
                durationMs = 120L,
                startAtMs = 10L,
                steps = listOf(
                    ResearchStepSpec("b1", "Four", ResearchStepIcon.CLOCK, 10L),
                ),
            ),
        ),
        answer = ResearchAnswerSpec("Lead", listOf("One point")),
        loadingAtMs = 50L,
        answerDelayMs = 10L,
    )

    @Test
    fun `timeline publishes tasks steps findings and answer`() = runBlocking {
        val player = ResearchRunPlayer(
            scope = this,
            spec = fastSpec(),
            now = { System.nanoTime() / 1_000_000L },
        )

        player.play().join()

        val state = player.state
        assertEquals(ResearchRunPhase.DONE, state.phase)
        assertEquals("Done", state.statusLabel)
        assertEquals("Restart", state.actionLabel)
        assertEquals(2, state.totalAgents)
        assertEquals(listOf("alpha", "beta"), state.tasks.map { it.id })
        assertEquals(listOf(3, 1), state.tasks.map { it.steps.size })
        assertTrue(state.tasks.all { it.phase == ResearchTaskPhase.DONE })
        assertTrue(state.tasks.all { !it.loading })
        assertEquals("Alpha done", state.tasks[0].finding)
        assertEquals("Beta done", state.tasks[1].finding)
        assertTrue(state.tasks[0].elapsedMillis >= 70L)
        assertNotNull(state.answer)
        assertEquals("Lead", state.answer?.lead)
        assertEquals(1, state.answer?.points?.size)
        assertEquals(1, player.runId)
    }

    @Test
    fun `restart resets and replays the timeline`() = runBlocking {
        val player = ResearchRunPlayer(
            scope = this,
            spec = fastSpec(),
            now = { System.nanoTime() / 1_000_000L },
        )
        player.play().join()
        assertEquals(ResearchRunPhase.DONE, player.state.phase)

        player.play().join()
        assertEquals(2, player.runId)
        assertEquals(ResearchRunPhase.DONE, player.state.phase)
        assertEquals(2, player.state.tasks.size)
    }

    @Test
    fun `stop cancels the run and keeps started tasks`() = runBlocking {
        val spec = fastSpec().copy(
            tasks = listOf(
                ResearchTaskSpec(
                    id = "alpha",
                    title = "Alpha",
                    finding = "Alpha done",
                    durationMs = 1_000L,
                    startAtMs = 0L,
                    steps = listOf(
                        ResearchStepSpec("a1", "One", ResearchStepIcon.SEARCH, 10L),
                    ),
                ),
            ),
        )
        val player = ResearchRunPlayer(
            scope = this,
            spec = spec,
            now = { System.nanoTime() / 1_000_000L },
        )
        val job = player.play()
        delay(40L)
        player.stop()
        job.join()

        val state = player.state
        assertEquals(ResearchRunPhase.STOPPED, state.phase)
        assertEquals("Stopped", state.statusLabel)
        assertEquals("Restart", state.actionLabel)
        assertEquals(1, state.tasks.size)
        assertEquals(ResearchTaskPhase.RUNNING, state.tasks.single().phase)
        assertEquals(1, state.tasks.single().steps.size)
        assertTrue(job.isCancelled)
    }

    @Test
    fun `finished tasks expand and collapse`() = runBlocking {
        val player = ResearchRunPlayer(
            scope = this,
            spec = fastSpec(),
            now = { System.nanoTime() / 1_000_000L },
        )
        player.play().join()
        assertFalse(player.state.tasks[0].expanded)
        player.toggleTask("alpha")
        assertTrue(player.state.tasks[0].expanded)
        player.toggleTask("alpha")
        assertFalse(player.state.tasks[0].expanded)
    }
}
