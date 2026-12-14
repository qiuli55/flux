package top.qiuli55.flux.mobile.ui.research

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode
import top.qiuli55.flux.mobile.ui.v2.FluxV2Theme

/** Research run 卡片的渲染、展开收起和 Stop / Restart 语义。 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w420dp-h1000dp-mdpi")
class ResearchRunUiTest {

    @get:Rule
    val rule = createComposeRule()

    private fun steps(prefix: String, titles: List<String>, icons: List<ResearchStepIcon>) =
        titles.mapIndexed { index, title ->
            ResearchStepState(
                id = "$prefix-$index",
                title = title,
                icon = icons[index],
            )
        }

    private fun runningState() = ResearchRunState(
        question = "Which e-bike under \$2,000 suits a 15 km hilly commute?",
        splitLabel = "Split into 3 parallel tasks",
        agentCount = 3,
        phase = ResearchRunPhase.RUNNING,
        elapsedSeconds = 2.2,
        sources = 6,
        tokens = 4_400,
        tasks = listOf(
            ResearchTaskState(
                id = "torque",
                title = "Compare motor torque on climbs",
                finding = "3 bikes over 80 Nm",
                phase = ResearchTaskPhase.DONE,
                elapsedMillis = 4_700,
                steps = steps(
                    "torque",
                    listOf("Searching mid-drive torque tests", "Reading 6 reviews"),
                    listOf(ResearchStepIcon.SEARCH, ResearchStepIcon.REVIEWS),
                ),
            ),
            ResearchTaskState(
                id = "range",
                title = "Check real-world battery range",
                phase = ResearchTaskPhase.RUNNING,
                elapsedMillis = 2_600,
                loading = true,
                steps = steps(
                    "range",
                    listOf("Searching owner range reports", "Retried after rate limit"),
                    listOf(ResearchStepIcon.SEARCH, ResearchStepIcon.CLOCK),
                ),
            ),
        ),
    )

    private fun doneState() = ResearchRunState(
        question = "Which e-bike under \$2,000 suits a 15 km hilly commute?",
        splitLabel = "Split into 3 parallel tasks",
        agentCount = 3,
        phase = ResearchRunPhase.DONE,
        elapsedSeconds = 6.4,
        sources = 14,
        tokens = 12_200,
        answer = ResearchAnswerState(
            lead = "The Vela Trail fits best:",
            points = listOf(
                "Its 85 Nm mid-drive handles the climbs",
                "The battery covers the 30 km round trip with charge to spare",
                "It costs \$1,849 with a 2-year warranty",
            ),
        ),
        tasks = listOf(
            ResearchTaskState(
                id = "torque",
                title = "Compare motor torque on climbs",
                finding = "3 bikes over 80 Nm",
                phase = ResearchTaskPhase.DONE,
                elapsedMillis = 4_700,
                steps = steps(
                    "torque",
                    listOf("Searching mid-drive torque tests", "Reading 6 reviews"),
                    listOf(ResearchStepIcon.SEARCH, ResearchStepIcon.REVIEWS),
                ),
            ),
            ResearchTaskState(
                id = "range",
                title = "Check real-world battery range",
                finding = "All 3 cover 30 km on one charge",
                phase = ResearchTaskPhase.DONE,
                elapsedMillis = 6_000,
                steps = steps(
                    "range",
                    listOf("Searching owner range reports", "Reading 4 long-term tests"),
                    listOf(ResearchStepIcon.SEARCH, ResearchStepIcon.REVIEWS),
                ),
            ),
            ResearchTaskState(
                id = "price",
                title = "Find prices and warranty terms",
                finding = "Best price \$1,849",
                phase = ResearchTaskPhase.DONE,
                elapsedMillis = 4_300,
                steps = steps(
                    "price",
                    listOf("Searching 5 retailers", "Reading warranty terms"),
                    listOf(ResearchStepIcon.SEARCH, ResearchStepIcon.SHIELD),
                ),
            ),
        ),
    )

    private fun setCard(
        state: () -> ResearchRunState,
        onToggleTask: (String) -> Unit = {},
        onStopRestart: () -> Unit = {},
    ) {
        rule.setContent {
            FluxV2Theme(mode = ThemeMode.LIGHT, reduceMotion = true) {
                Column(
                    Modifier
                        .fillMaxSize()
                        .background(FluxTheme.colors.canvas)
                        .padding(16.dp),
                ) {
                    ResearchRunCard(
                        state = state(),
                        onToggleTask = onToggleTask,
                        onStopRestart = onStopRestart,
                    )
                }
            }
        }
    }

    @Test
    fun `running card shows parallel tasks live duration and stop`() {
        var stopped = false
        setCard({ runningState() }, onStopRestart = { stopped = true })

        rule.onNodeWithTag(ResearchRunTestTags.CARD).assertIsDisplayed()
        rule.onNodeWithText("Research run").assertIsDisplayed()
        rule.onNodeWithText("3 agents in parallel").assertIsDisplayed()
        rule.onNodeWithText("2 working").assertIsDisplayed()
        rule.onNodeWithText("Which e-bike under \$2,000 suits a 15 km hilly commute?")
            .assertIsDisplayed()
        rule.onNodeWithText("Split into 3 parallel tasks").assertIsDisplayed()
        rule.onNodeWithText("Compare motor torque on climbs").assertIsDisplayed()
        rule.onNodeWithText("Check real-world battery range").assertIsDisplayed()
        rule.onNodeWithText("4.7s").assertIsDisplayed()
        rule.onNodeWithText("2.6s").assertIsDisplayed()
        rule.onNodeWithText("3 bikes over 80 Nm").assertIsDisplayed()
        rule.onNodeWithText("Searching owner range reports").assertIsDisplayed()
        rule.onNodeWithText("Searching mid-drive torque tests").assertDoesNotExist()

        rule.onNodeWithText("Time").assertIsDisplayed()
        rule.onNodeWithText("2.2s").assertIsDisplayed()
        rule.onNodeWithText("Sources").assertIsDisplayed()
        rule.onNodeWithText("6").assertIsDisplayed()
        rule.onNodeWithText("Tokens").assertIsDisplayed()
        rule.onNodeWithText("4.4k").assertIsDisplayed()

        rule.onNodeWithText("Stop").assertIsDisplayed().performClick()
        assertTrue(stopped)
    }

    @Test
    fun `finished card collapses tasks into findings and reveals answer`() {
        var state by mutableStateOf(doneState())
        setCard({ state }, onToggleTask = { state = state.withTaskToggled(it) })

        rule.onNodeWithText("Done").assertIsDisplayed()
        rule.onNodeWithText("3 bikes over 80 Nm").assertIsDisplayed()
        rule.onNodeWithText("All 3 cover 30 km on one charge").assertIsDisplayed()
        rule.onNodeWithText("Best price \$1,849").assertIsDisplayed()
        rule.onNodeWithText("Searching mid-drive torque tests").assertDoesNotExist()

        rule.onNodeWithText("Answer").assertIsDisplayed()
        rule.onNodeWithText("The Vela Trail fits best:").assertIsDisplayed()
        rule.onNodeWithText("Its 85 Nm mid-drive handles the climbs").assertIsDisplayed()
        rule.onNodeWithText("The battery covers the 30 km round trip with charge to spare")
            .assertIsDisplayed()
        rule.onNodeWithText("It costs \$1,849 with a 2-year warranty").assertIsDisplayed()
        rule.onNodeWithText("Restart").assertIsDisplayed()

        rule.onNodeWithTag(ResearchRunTestTags.task("torque")).performClick()
        rule.onNodeWithText("Searching mid-drive torque tests").assertIsDisplayed()

        rule.onNodeWithTag(ResearchRunTestTags.task("torque")).performClick()
        rule.onNodeWithText("Searching mid-drive torque tests").assertDoesNotExist()
    }

    @Test
    fun `stopped card keeps findings and offers restart`() {
        val stopped = runningState().copy(phase = ResearchRunPhase.STOPPED)
        setCard({ stopped })

        rule.onNodeWithText("Stopped").assertIsDisplayed()
        rule.onNodeWithText("Restart").assertIsDisplayed()
        rule.onNodeWithText("3 bikes over 80 Nm").assertIsDisplayed()
        rule.onNodeWithText("Searching owner range reports").assertIsDisplayed()
    }
}
