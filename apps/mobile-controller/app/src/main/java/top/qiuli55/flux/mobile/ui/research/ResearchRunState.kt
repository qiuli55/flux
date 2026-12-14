package top.qiuli55.flux.mobile.ui.research

import androidx.compose.runtime.Immutable
import java.util.Locale
import kotlin.random.Random

/** Research run 的整体阶段。 */
enum class ResearchRunPhase { RUNNING, DONE, STOPPED }

/** 单个并行任务的阶段；任务进入状态时即视为已开始。 */
enum class ResearchTaskPhase { RUNNING, DONE }

/** 子步骤图标，对应 demo 里的 search / reviews / table / clock / tag / shield。 */
enum class ResearchStepIcon { SEARCH, REVIEWS, TABLE, CLOCK, TAG, SHIELD }

@Immutable
data class ResearchStepState(
    val id: String,
    val title: String,
    val icon: ResearchStepIcon,
)

@Immutable
data class ResearchTaskState(
    val id: String,
    val title: String,
    val finding: String = "",
    val steps: List<ResearchStepState> = emptyList(),
    val phase: ResearchTaskPhase = ResearchTaskPhase.RUNNING,
    val elapsedMillis: Long = 0L,
    val loading: Boolean = false,
    val expanded: Boolean = false,
)

@Immutable
data class ResearchAnswerState(
    val lead: String,
    val points: List<String>,
)

/**
 * 并行研究任务的完整展示状态。
 *
 * 事件源（mock 时间线或后端事件）只需要推进这个对象：
 * 任务开始 / 子步骤出现 / loading 占位 / 任务完成 / 指标 tick / 答案。
 * UI 不关心事件来自哪里，接入真实并行任务时替换 [ResearchRunPlayer] 即可。
 */
@Immutable
data class ResearchRunState(
    val question: String = "",
    val splitLabel: String = "",
    val tasks: List<ResearchTaskState> = emptyList(),
    val answer: ResearchAnswerState? = null,
    val phase: ResearchRunPhase = ResearchRunPhase.RUNNING,
    val elapsedSeconds: Double = 0.0,
    val sources: Int = 0,
    val tokens: Int = 0,
    val agentCount: Int = 0,
) {
    /** 计划中的 agent 数；事件源还没给出总数时退回已出现的任务数。 */
    val totalAgents: Int get() = agentCount.coerceAtLeast(tasks.size)

    /** 还在工作的 agent 数：已排队但尚未出现的任务也算在跑。 */
    val runningTaskCount: Int
        get() = when (phase) {
            ResearchRunPhase.RUNNING ->
                (totalAgents - tasks.count { it.phase == ResearchTaskPhase.DONE }).coerceAtLeast(0)
            ResearchRunPhase.DONE, ResearchRunPhase.STOPPED -> 0
        }

    val actionLabel: String get() = if (phase == ResearchRunPhase.RUNNING) "Stop" else "Restart"

    val statusLabel: String
        get() = when (phase) {
            ResearchRunPhase.RUNNING -> "$runningTaskCount working"
            ResearchRunPhase.DONE -> "Done"
            ResearchRunPhase.STOPPED -> "Stopped"
        }
}

fun ResearchRunState.withTaskStarted(task: ResearchTaskState): ResearchRunState {
    if (phase != ResearchRunPhase.RUNNING || tasks.any { it.id == task.id }) return this
    return copy(tasks = tasks + task)
}

fun ResearchRunState.withStepAdded(taskId: String, step: ResearchStepState): ResearchRunState {
    if (phase != ResearchRunPhase.RUNNING) return this
    return copy(
        tasks = tasks.map { task ->
            if (task.id != taskId || task.steps.any { it.id == step.id }) {
                task
            } else {
                task.copy(steps = task.steps + step)
            }
        },
    )
}

fun ResearchRunState.withLoadingStarted(taskId: String): ResearchRunState {
    if (phase != ResearchRunPhase.RUNNING) return this
    return copy(
        tasks = tasks.map { task ->
            if (task.id == taskId && task.phase == ResearchTaskPhase.RUNNING) {
                task.copy(loading = true)
            } else {
                task
            }
        },
    )
}

fun ResearchRunState.withTaskCompleted(
    taskId: String,
    elapsedMillis: Long,
    finding: String,
): ResearchRunState {
    if (phase != ResearchRunPhase.RUNNING) return this
    return copy(
        tasks = tasks.map { task ->
            if (task.id != taskId) {
                task
            } else {
                task.copy(
                    phase = ResearchTaskPhase.DONE,
                    elapsedMillis = elapsedMillis.coerceAtLeast(0L),
                    finding = finding,
                    loading = false,
                    expanded = false,
                )
            }
        },
    )
}

fun ResearchRunState.withTaskToggled(taskId: String): ResearchRunState {
    return copy(
        tasks = tasks.map { task ->
            if (task.id == taskId && task.phase == ResearchTaskPhase.DONE) {
                task.copy(expanded = !task.expanded)
            } else {
                task
            }
        },
    )
}

fun ResearchRunState.withAnswerReady(answer: ResearchAnswerState): ResearchRunState {
    if (phase != ResearchRunPhase.RUNNING) return this
    return copy(answer = answer, phase = ResearchRunPhase.DONE)
}

fun ResearchRunState.withMetricsTicked(
    elapsedSeconds: Double,
    sources: Int,
    tokens: Int,
): ResearchRunState {
    if (phase != ResearchRunPhase.RUNNING) return this
    return copy(elapsedSeconds = elapsedSeconds, sources = sources, tokens = tokens)
}

fun ResearchRunState.stopped(): ResearchRunState {
    if (phase != ResearchRunPhase.RUNNING) return this
    return copy(phase = ResearchRunPhase.STOPPED)
}

internal fun formatResearchDuration(millis: Long): String =
    String.format(Locale.US, "%.1fs", millis.coerceAtLeast(0L) / 1000.0)

internal fun formatResearchElapsed(seconds: Double): String =
    String.format(Locale.US, "%.1fs", seconds.coerceAtLeast(0.0))

internal fun formatResearchTokens(tokens: Int): String =
    if (tokens < 1_000) tokens.toString() else String.format(Locale.US, "%.1fk", tokens / 1000.0)

private const val SCRAMBLE_LOWER = "abcdefghijklmnopqrstuvwxyz"
private const val SCRAMBLE_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
private const val SCRAMBLE_ALL = SCRAMBLE_LOWER + SCRAMBLE_UPPER

/**
 * 文字解码：[progress] 之前保留原文，之后逐字替换成同类乱码。
 * 空格原样保留，避免解码过程中折行位置乱跳。
 */
internal fun decodeResearchText(
    text: String,
    progress: Float,
    random: Random = Random.Default,
): String {
    val clamped = progress.coerceIn(0f, 1f)
    if (clamped >= 1f) return text
    val fixed = (clamped * text.length).toInt()
    return buildString(text.length) {
        text.forEachIndexed { index, char ->
            append(if (index < fixed) char else scrambleResearchChar(char, random))
        }
    }
}

internal fun scrambleResearchChar(char: Char, random: Random): Char = when {
    char.isWhitespace() -> char
    char.isDigit() -> '0' + random.nextInt(10)
    char in 'a'..'z' -> SCRAMBLE_LOWER[random.nextInt(SCRAMBLE_LOWER.length)]
    char in 'A'..'Z' -> SCRAMBLE_UPPER[random.nextInt(SCRAMBLE_UPPER.length)]
    else -> SCRAMBLE_ALL[random.nextInt(SCRAMBLE_ALL.length)]
}

// ------------------------------------------------------------------ mock 数据

@Immutable
data class ResearchStepSpec(
    val id: String,
    val title: String,
    val icon: ResearchStepIcon,
    /** 相对任务开始的时刻。 */
    val atMs: Long,
)

@Immutable
data class ResearchTaskSpec(
    val id: String,
    val title: String,
    val finding: String,
    val durationMs: Long,
    /** 相对整次 run 开始的时刻。 */
    val startAtMs: Long,
    val steps: List<ResearchStepSpec>,
)

@Immutable
data class ResearchAnswerSpec(
    val lead: String,
    val points: List<String>,
)

@Immutable
data class ResearchRunSpec(
    val question: String,
    val splitLabel: String,
    val tasks: List<ResearchTaskSpec>,
    val answer: ResearchAnswerSpec,
    /** 每个任务开始后多久出现末尾的 loading 占位。 */
    val loadingAtMs: Long = 2_700L,
    /** 所有任务完成后多久出现最终答案。 */
    val answerDelayMs: Long = 450L,
) {
    companion object {
        /** 与小红书参考录屏一致的 mock 数据。 */
        val Demo: ResearchRunSpec = ResearchRunSpec(
            question = "Which e-bike under \$2,000 suits a 15 km hilly commute?",
            splitLabel = "Split into 3 parallel tasks",
            tasks = listOf(
                ResearchTaskSpec(
                    id = "torque",
                    title = "Compare motor torque on climbs",
                    finding = "3 bikes over 80 Nm",
                    durationMs = 4_700L,
                    startAtMs = 700L,
                    steps = listOf(
                        ResearchStepSpec(
                            id = "torque-search",
                            title = "Searching mid-drive torque tests",
                            icon = ResearchStepIcon.SEARCH,
                            atMs = 520L,
                        ),
                        ResearchStepSpec(
                            id = "torque-reviews",
                            title = "Reading 6 reviews",
                            icon = ResearchStepIcon.REVIEWS,
                            atMs = 1_250L,
                        ),
                        ResearchStepSpec(
                            id = "torque-table",
                            title = "Extracting torque figures",
                            icon = ResearchStepIcon.TABLE,
                            atMs = 1_980L,
                        ),
                    ),
                ),
                ResearchTaskSpec(
                    id = "range",
                    title = "Check real-world battery range",
                    finding = "All 3 cover 30 km on one charge",
                    durationMs = 6_000L,
                    startAtMs = 1_050L,
                    steps = listOf(
                        ResearchStepSpec(
                            id = "range-search",
                            title = "Searching owner range reports",
                            icon = ResearchStepIcon.SEARCH,
                            atMs = 520L,
                        ),
                        ResearchStepSpec(
                            id = "range-clock",
                            title = "Retried after rate limit",
                            icon = ResearchStepIcon.CLOCK,
                            atMs = 1_250L,
                        ),
                        ResearchStepSpec(
                            id = "range-reviews",
                            title = "Reading 4 long-term tests",
                            icon = ResearchStepIcon.REVIEWS,
                            atMs = 1_980L,
                        ),
                    ),
                ),
                ResearchTaskSpec(
                    id = "price",
                    title = "Find prices and warranty terms",
                    finding = "Best price \$1,849",
                    durationMs = 4_300L,
                    startAtMs = 1_400L,
                    steps = listOf(
                        ResearchStepSpec(
                            id = "price-search",
                            title = "Searching 5 retailers",
                            icon = ResearchStepIcon.SEARCH,
                            atMs = 520L,
                        ),
                        ResearchStepSpec(
                            id = "price-tag",
                            title = "Comparing prices",
                            icon = ResearchStepIcon.TAG,
                            atMs = 1_250L,
                        ),
                        ResearchStepSpec(
                            id = "price-shield",
                            title = "Reading warranty terms",
                            icon = ResearchStepIcon.SHIELD,
                            atMs = 1_980L,
                        ),
                    ),
                ),
            ),
            answer = ResearchAnswerSpec(
                lead = "The Vela Trail fits best:",
                points = listOf(
                    "Its 85 Nm mid-drive handles the climbs",
                    "The battery covers the 30 km round trip with charge to spare",
                    "It costs \$1,849 with a 2-year warranty",
                ),
            ),
        )
    }
}
