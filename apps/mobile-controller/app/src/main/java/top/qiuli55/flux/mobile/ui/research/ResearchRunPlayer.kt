package top.qiuli55.flux.mobile.ui.research

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlin.random.Random
import kotlin.coroutines.coroutineContext
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/**
 * mock 并行研究任务的时间线播放器。
 *
 * 只把事件推进为 [ResearchRunState]：任务开始、子步骤出现、loading 占位、
 * 任务完成、指标 tick、最终答案。接入真实并行任务时保持同一个 state 形状，
 * 用后端事件源替换这里的 `play()` 即可，卡片 UI 不需要改。
 */
class ResearchRunPlayer(
    private val scope: CoroutineScope,
    val spec: ResearchRunSpec = ResearchRunSpec.Demo,
    private val now: () -> Long = { System.nanoTime() / 1_000_000L },
    private val random: Random = Random.Default,
    private val metricsStartMs: Long = 900L,
    private val metricsIntervalMs: Long = 200L,
) {
    var state by mutableStateOf(initialState())
        private set

    /** 每次 play 自增，页面用它重放入场动效。 */
    var runId by mutableIntStateOf(0)
        private set

    private var runJob: Job? = null
    private var runToken = 0
    private val taskStarts = mutableMapOf<String, Long>()

    fun play(): Job {
        cancel()
        runId++
        val token = ++runToken
        taskStarts.clear()
        state = initialState()
        val startedAt = now()
        val job = scope.launch {
            val metricsJob = launch { runMetrics(startedAt, token) }
            val clocksJob = launch { runClocks(token) }
            try {
                coroutineScope {
                    spec.tasks.forEach { task ->
                        launch { runTask(task, startedAt, token) }
                    }
                }
                if (token != runToken) return@launch
                delay(spec.answerDelayMs)
                if (token != runToken) return@launch
                state = state.withAnswerReady(
                    ResearchAnswerState(spec.answer.lead, spec.answer.points),
                )
            } finally {
                metricsJob.cancel()
                clocksJob.cancel()
            }
        }
        runJob = job
        return job
    }

    fun stop() {
        if (state.phase != ResearchRunPhase.RUNNING) return
        runToken++
        runJob?.cancel()
        runJob = null
        state = state.stopped()
    }

    /** 已完成任务可展开 / 收起子步骤；运行中的任务忽略。 */
    fun toggleTask(taskId: String) {
        state = state.withTaskToggled(taskId)
    }

    fun cancel() {
        runToken++
        runJob?.cancel()
        runJob = null
    }

    private fun initialState(): ResearchRunState = ResearchRunState(
        question = spec.question,
        splitLabel = spec.splitLabel,
        agentCount = spec.tasks.size,
    )

    private suspend fun runTask(taskSpec: ResearchTaskSpec, startedAt: Long, token: Int) {
        val taskStart = startedAt + taskSpec.startAtMs
        waitUntil(taskStart, token) ?: return
        taskStarts[taskSpec.id] = taskStart
        state = state.withTaskStarted(
            ResearchTaskState(
                id = taskSpec.id,
                title = taskSpec.title,
                steps = emptyList(),
                phase = ResearchTaskPhase.RUNNING,
            ),
        )

        for (step in taskSpec.steps) {
            waitUntil(taskStart + step.atMs, token) ?: return
            state = state.withStepAdded(
                taskSpec.id,
                ResearchStepState(id = step.id, title = step.title, icon = step.icon),
            )
        }

        waitUntil(taskStart + spec.loadingAtMs, token) ?: return
        state = state.withLoadingStarted(taskSpec.id)

        val taskEnd = taskStart + taskSpec.durationMs
        waitUntil(taskEnd, token) ?: return
        state = state.withTaskCompleted(
            taskId = taskSpec.id,
            elapsedMillis = (now() - taskStart).coerceAtLeast(0L),
            finding = taskSpec.finding,
        )
    }

    private suspend fun runClocks(token: Int) {
        while (coroutineContext.isActive && token == runToken) {
            delay(100)
            if (token != runToken) return
            val current = now()
            state = state.copy(
                tasks = state.tasks.map { task ->
                    val start = taskStarts[task.id]
                    if (task.phase == ResearchTaskPhase.RUNNING && start != null) {
                        task.copy(elapsedMillis = (current - start).coerceAtLeast(0L))
                    } else {
                        task
                    }
                },
            )
        }
    }

    private suspend fun runMetrics(startedAt: Long, token: Int) {
        delay(metricsStartMs)
        while (coroutineContext.isActive && token == runToken && state.phase == ResearchRunPhase.RUNNING) {
            state = state.withMetricsTicked(
                elapsedSeconds = state.elapsedSeconds + metricsIntervalMs / 1000.0,
                sources = state.sources + if (random.nextFloat() < 0.6f) 1 else 0,
                tokens = state.tokens + 250 + random.nextInt(300),
            )
            delay(metricsIntervalMs)
        }
    }

    private suspend fun waitUntil(target: Long, token: Int): Unit? {
        // target 是绝对时间戳（startedAt + 偏移），必须和 now() 同基准相减；
        // 早先写成 target - (now() - startedAt) 会把绝对值与相对值混算，delay 出天文数字。
        while (token == runToken) {
            val remaining = target - now()
            if (remaining <= 0L) return Unit
            delay(remaining)
        }
        return null
    }
}
