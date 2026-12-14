package top.qiuli55.flux.mobile.ui.research

import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Research run 的状态推进、mock 时间线与文字解码。 */
class ResearchRunStateTest {

    @Test
    fun `demo spec keeps the recorded parallel timeline`() {
        val spec = ResearchRunSpec.Demo
        assertEquals(3, spec.tasks.size)
        assertEquals(listOf(700L, 1_050L, 1_400L), spec.tasks.map { it.startAtMs })
        assertEquals(listOf(4_700L, 6_000L, 4_300L), spec.tasks.map { it.durationMs })
        spec.tasks.forEach { task ->
            assertEquals(3, task.steps.size)
            assertEquals(listOf(520L, 1_250L, 1_980L), task.steps.map { it.atMs })
        }
        assertEquals(3, spec.answer.points.size)
        assertEquals(2_700L, spec.loadingAtMs)
        assertEquals(450L, spec.answerDelayMs)
    }

    @Test
    fun `planned agents count as working before their task row appears`() {
        val state = ResearchRunState(agentCount = 3)
        assertEquals(3, state.totalAgents)
        assertEquals(3, state.runningTaskCount)
        assertEquals("3 working", state.statusLabel)

        val oneDone = state.copy(
            tasks = listOf(
                ResearchTaskState(
                    id = "a",
                    title = "A",
                    phase = ResearchTaskPhase.DONE,
                    finding = "done",
                ),
            ),
        )
        assertEquals(2, oneDone.runningTaskCount)
        assertEquals("2 working", oneDone.statusLabel)
    }

    @Test
    fun `task events append steps and collapse into a finding`() {
        var state = ResearchRunState(agentCount = 1)
        val task = ResearchTaskState(id = "torque", title = "Compare torque")
        state = state.withTaskStarted(task)
        assertEquals(1, state.tasks.size)
        assertEquals(ResearchTaskPhase.RUNNING, state.tasks.single().phase)

        state = state.withStepAdded(
            "torque",
            ResearchStepState("step-1", "Searching torque tests", ResearchStepIcon.SEARCH),
        )
        state = state.withLoadingStarted("torque")
        assertTrue(state.tasks.single().loading)
        assertEquals(1, state.tasks.single().steps.size)

        state = state.withTaskCompleted(
            taskId = "torque",
            elapsedMillis = 4_700L,
            finding = "3 bikes over 80 Nm",
        )
        val done = state.tasks.single()
        assertEquals(ResearchTaskPhase.DONE, done.phase)
        assertEquals(4_700L, done.elapsedMillis)
        assertEquals("3 bikes over 80 Nm", done.finding)
        assertFalse(done.loading)
        assertFalse(done.expanded)
    }

    @Test
    fun `only finished tasks can be expanded`() {
        val running = ResearchRunState(
            tasks = listOf(ResearchTaskState(id = "a", title = "A")),
        )
        assertFalse(running.withTaskToggled("a").tasks.single().expanded)

        val done = running.copy(
            tasks = listOf(
                ResearchTaskState(
                    id = "a",
                    title = "A",
                    phase = ResearchTaskPhase.DONE,
                    finding = "ok",
                ),
            ),
        )
        assertTrue(done.withTaskToggled("a").tasks.single().expanded)
        assertFalse(
            done.withTaskToggled("a").withTaskToggled("a").tasks.single().expanded,
        )
    }

    @Test
    fun `answer finishes the run and stop freezes it`() {
        val answer = ResearchAnswerState("Lead", listOf("One", "Two"))
        val finished = ResearchRunState(agentCount = 3)
            .withAnswerReady(answer)
        assertEquals(ResearchRunPhase.DONE, finished.phase)
        assertEquals(answer, finished.answer)
        assertEquals("Done", finished.statusLabel)
        assertEquals("Restart", finished.actionLabel)

        val stopped = ResearchRunState(agentCount = 3).stopped()
        assertEquals(ResearchRunPhase.STOPPED, stopped.phase)
        assertEquals("Stopped", stopped.statusLabel)
        assertEquals("Restart", stopped.actionLabel)
        assertEquals(0, stopped.runningTaskCount)
    }

    @Test
    fun `durations and tokens use compact numeric labels`() {
        assertEquals("0.0s", formatResearchDuration(0L))
        assertEquals("4.7s", formatResearchDuration(4_700L))
        assertEquals("2.2s", formatResearchElapsed(2.2))
        assertEquals("6", formatResearchTokens(6))
        assertEquals("999", formatResearchTokens(999))
        assertEquals("1.0k", formatResearchTokens(1_000))
        assertEquals("4.4k", formatResearchTokens(4_400))
        assertEquals("12.0k", formatResearchTokens(12_000))
    }

    @Test
    fun `text decoding keeps spaces and converges on the target`() {
        val text = "Which e-bike under 2000 suits a 15 km commute?"
        val random = Random(7)
        val start = decodeResearchText(text, 0f, random)
        assertEquals(text.length, start.length)
        text.forEachIndexed { index, char ->
            if (char.isWhitespace()) assertEquals(char, start[index])
        }

        val half = decodeResearchText(text, .5f, random)
        val fixed = (text.length * .5f).toInt()
        assertEquals(text.take(fixed), half.take(fixed))
        assertEquals(text, decodeResearchText(text, 1f, random))

        assertTrue(scrambleResearchChar('4', Random(1)).isDigit())
        assertTrue(scrambleResearchChar('q', Random(2)) in 'a'..'z')
        assertTrue(scrambleResearchChar('Q', Random(3)) in 'A'..'Z')
        assertTrue(scrambleResearchChar('中', Random(4)).isLetter())
    }
}
