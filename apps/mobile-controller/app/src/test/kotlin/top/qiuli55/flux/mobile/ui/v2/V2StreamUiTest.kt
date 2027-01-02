package top.qiuli55.flux.mobile.ui.v2

import android.content.ClipboardManager
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeDown
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.TaskRunSummary

/**
 * 多阶段流式输出的 Compose 交互测试（Robolectric，JVM 上跑）。
 *
 * 覆盖：
 *  - 思考块：进行中扫光 + 展开，结束后自动收起成「思考过程」，点一下可重新展开；
 *  - 命令组 / 工具组：进行中展开并显示已用时，结束后自动收起为「运行了 N 条命令」；
 *    组内每条可展开，输出默认隐藏、展开后才出现；
 *  - 阶段交替：思考 / 正文 / 命令组 / 工具组按时间线顺序渲染；
 *  - 底部状态：进行中显示动作，结束后留总用时；
 *  - 连接状态行、自动跟随、停止按钮；
 *  - 收尾回归：重复消息 id 不会再撞 LazyColumn key 闪退。
 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2StreamUiTest {

    @get:Rule
    val rule = createComposeRule()

    private fun chatState() = V2ChatState(
        conversationId = "task-1",
        title = "构建失败排查",
        device = "本机",
        agentId = "codex-agent",
        model = "deepseek-v4.1-flash",
    )

    private fun history(count: Int): List<V2Message> = (1..count).map { index ->
        V2Message(
            role = V2MessageRole.AGENT,
            text = "历史消息 $index：" + "日志内容 ".repeat(6),
            time = "12:00",
            id = "m-$index",
        )
    }

    private fun textSnapshot(
        text: String,
        active: Boolean = true,
        revision: Int = 1,
    ) = StreamUiSnapshot(
        stages = listOf(StreamTextStage(id = "text-1", text = text, phase = StreamTextPhase.FINAL_ANSWER)),
        liveActive = active,
        runStartedAtMs = 1_000L,
        revision = revision,
    )

    private fun commandStep(
        id: String,
        detail: String,
        status: StreamToolStatus,
        output: String = "",
    ) = StreamToolStep(
        id = id,
        name = "shell",
        detail = detail,
        output = output,
        status = status,
        category = "command",
    )

    @Composable
    private fun StreamStagesColumn(stream: StreamUiSnapshot) {
        LazyColumn {
            item(key = "timeline") {
                StreamTimeline(
                    rows = stream.stages.timelineRows(),
                    errorLines = stream.errorLines,
                    currentStageId = stream.stages.lastOrNull()?.id?.takeIf { stream.liveActive },
                )
            }
            if (!stream.liveActive) item(key = "footer") { StreamRunFooter(stream) }
        }
    }

    // ------------------------------------------------------------ 动效 / 结构

    @Test
    fun `stage rows stagger by order and cap at 240ms`() {
        assertEquals(0, streamRowEnterDelayMs(0))
        assertEquals(35, streamRowEnterDelayMs(1))
        assertEquals(70, streamRowEnterDelayMs(2))
        assertEquals(240, streamRowEnterDelayMs(7))
        assertEquals(240, streamRowEnterDelayMs(100))
        assertEquals(0, streamRowEnterDelayMs(-1))
    }

    @Test
    fun `timeline draws a spine with a status node per row`() {
        val ended = System.currentTimeMillis()
        rule.setContent {
            StreamStagesColumn(
                StreamUiSnapshot(
                    stages = listOf(
                        StreamThoughtStage(
                            id = "thought-1",
                            text = "先确认目录。",
                            startedAtMs = ended - 3_000L,
                            active = true,
                        ),
                        StreamTextStage(id = "text-1", text = "先看一下项目结构。"),
                        StreamToolGroupStage(
                            id = "group-1",
                            type = StreamStageType.COMMAND,
                            steps = listOf(
                                commandStep("c1", "ls apps/", StreamToolStatus.RUNNING),
                            ),
                            startedAtMs = ended - 1_000L,
                            open = true,
                        ),
                    ),
                    liveActive = true,
                    runStartedAtMs = ended - 3_000L,
                ),
            )
        }

        rule.onNodeWithTag(V2StreamTags.TIMELINE).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.TIMELINE_SPINE).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.row("thought-1")).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.row("text-1")).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.row("group-1")).assertIsDisplayed()
    }

    @Test
    fun `empty timeline while loading shows skeleton placeholders`() {
        rule.setContent {
            StreamTimeline(
                rows = emptyList(),
                errorLines = emptyList(),
                currentStageId = null,
            )
        }
        rule.onNodeWithTag(V2StreamTags.TIMELINE_SKELETON).assertIsDisplayed()
        rule.onAllNodesWithContentDescription("加载中").assertCountEquals(3)
    }

    @Test
    fun `working bar shows token ticker alongside shimmer label`() {
        rule.setContent {
            StreamWorkingBar(
                stream = StreamUiSnapshot(
                    liveActive = true,
                    runStartedAtMs = System.currentTimeMillis() - 4_000L,
                ),
                running = true,
                stopping = false,
                onStop = {},
                tokens = 1_234L,
            )
        }
        rule.onNodeWithTag(V2StreamTags.WORKING_LABEL).assertIsDisplayed()
        rule.onNodeWithContentDescription("1234 tokens").assertIsDisplayed()
    }

    @Test
    fun `running command stdout follows incremental output lines`() {
        var snapshot by mutableStateOf(
            StreamUiSnapshot(
                stages = listOf(
                    StreamToolGroupStage(
                        id = "group-1",
                        type = StreamStageType.COMMAND,
                        steps = listOf(
                            commandStep("c1", "npm run dev", StreamToolStatus.RUNNING, output = "starting"),
                        ),
                        startedAtMs = System.currentTimeMillis(),
                        open = true,
                    ),
                ),
                liveActive = true,
                runStartedAtMs = System.currentTimeMillis(),
                revision = 1,
            ),
        )
        rule.setContent { StreamStagesColumn(snapshot) }
        rule.onNodeWithText("starting").assertIsDisplayed()

        rule.runOnIdle {
            snapshot = snapshot.copy(
                stages = listOf(
                    StreamToolGroupStage(
                        id = "group-1",
                        type = StreamStageType.COMMAND,
                        steps = listOf(
                            commandStep(
                                "c1",
                                "npm run dev",
                                StreamToolStatus.RUNNING,
                                output = "starting\nready in 320ms\nlistening on :3000",
                            ),
                        ),
                        startedAtMs = snapshot.runStartedAtMs,
                        open = true,
                    ),
                ),
                revision = 2,
            )
        }
        rule.waitForIdle()
        rule.onNodeWithText("listening on :3000").assertIsDisplayed()
    }

    // ------------------------------------------------------------ 思考

    @Test
    fun `thinking is a single italic line that fades when it finishes`() {
        var snapshot by mutableStateOf(
            StreamUiSnapshot(
                stages = listOf(
                    StreamThoughtStage(
                        id = "thought-1",
                        text = "先看构建日志，\n再定位失败的模块。",
                        startedAtMs = System.currentTimeMillis(),
                        active = true,
                    ),
                ),
                liveActive = true,
                runStartedAtMs = System.currentTimeMillis(),
                revision = 1,
            ),
        )
        rule.setContent { StreamStagesColumn(snapshot) }

        // 进行中：只有一行（最后一句），没有边框、没有展开按钮、没有标题
        rule.onNodeWithTag(V2StreamTags.REASONING).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.REASONING_BODY).assertIsDisplayed()
        rule.onNodeWithText("再定位失败的模块。").assertIsDisplayed()
        rule.onNodeWithText("思考中…").assertDoesNotExist()
        rule.onNodeWithText("思考过程").assertDoesNotExist()
        rule.onNodeWithTag(V2StreamTags.REASONING_FULL).assertDoesNotExist()

        // 结束后：仍然是一行（第一句摘要），变灰淡化；点一下才展开全文
        rule.runOnIdle {
            snapshot = snapshot.copy(
                stages = listOf(
                    StreamThoughtStage(
                        id = "thought-1",
                        text = "先看构建日志，\n再定位失败的模块。",
                        startedAtMs = snapshot.runStartedAtMs,
                        endedAtMs = snapshot.runStartedAtMs + 3_000L,
                        active = false,
                    ),
                ),
                liveActive = false,
                runEndedAtMs = snapshot.runStartedAtMs + 3_000L,
                revision = 2,
            )
        }
        rule.waitForIdle()
        rule.onNodeWithText("先看构建日志，").assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.REASONING_FULL).assertDoesNotExist()

        rule.onNodeWithTag(V2StreamTags.REASONING_BODY).performClick()
        rule.onNodeWithTag(V2StreamTags.REASONING_FULL).assertIsDisplayed()
        rule.onNodeWithText("再定位失败的模块。", substring = true).assertIsDisplayed()
    }

    // ------------------------------------------------------------ 文案（纯函数）

    @Test
    fun `stream answer matching detects the duplicated final answer`() {
        // 完整相等：流式最终正文就是落库正文
        assertTrue(streamAnswerMatchesPersisted("  最终答案  ", "最终答案"))
        // 明显不同的两段：不能误判成重复
        assertTrue(!streamAnswerMatchesPersisted("中途小结", "最终答案"))
        // 长回答被 3000 字上限截成尾部：落库正文以流式尾部结尾也算同一段
        val tail = "尾".repeat(STREAM_TEXT_LIMIT)
        assertTrue(streamAnswerMatchesPersisted(tail, "开头".repeat(500) + tail))
        // 短正文不做「后缀」兜底，避免把碰巧同尾的短句误判成重复
        assertTrue(!streamAnswerMatchesPersisted("答案", "这是另一段答案"))
    }

    @Test
    fun `group title follows stage state`() {
        val runningGroup = StreamToolGroupStage(
            id = "g",
            type = StreamStageType.COMMAND,
            steps = listOf(commandStep("c1", "ls", StreamToolStatus.RUNNING)),
            startedAtMs = 1_000L,
            open = true,
        )
        assertEquals("正在运行命令 · 3秒", toolGroupTitle(runningGroup, 4_000L))

        val finishedGroup = runningGroup.copy(
            open = false,
            steps = listOf(commandStep("c1", "ls", StreamToolStatus.DONE)),
            endedAtMs = 4_000L,
        )
        assertEquals("运行了 1 条命令", toolGroupTitle(finishedGroup, 9_000L))
    }

    @Test
    fun `tool step title and subtitle split name from detail`() {
        val command = commandStep("c1", "npm run build", StreamToolStatus.RUNNING)
        assertEquals("npm run build", toolStepTitle(command))
        assertEquals("", toolStepSubtitle(command, "npm run build"))

        val tool = StreamToolStep(
            id = "t1",
            name = "read_file",
            detail = "{\"file_path\":\"src/a.ts\"}",
            category = "read",
        )
        assertEquals("read_file", toolStepTitle(tool))
        assertEquals("{\"file_path\":\"src/a.ts\"}", toolStepSubtitle(tool, "read_file"))
    }

    // ------------------------------------------------------------ 命令 / 工具组

    @Test
    fun `running command group is one line per command with live stdout tail`() {
        rule.setContent {
            StreamStagesColumn(
                StreamUiSnapshot(
                    stages = listOf(
                        StreamToolGroupStage(
                            id = "group-1",
                            type = StreamStageType.COMMAND,
                            steps = listOf(
                                commandStep("c1", "npm install", StreamToolStatus.RUNNING),
                                commandStep(
                                    "c2",
                                    "npm run dev",
                                    StreamToolStatus.RUNNING,
                                    output = "starting\nready in 320ms\nlistening on :3000",
                                ),
                            ),
                            startedAtMs = System.currentTimeMillis(),
                            open = true,
                        ),
                    ),
                    liveActive = true,
                    runStartedAtMs = System.currentTimeMillis(),
                ),
            )
        }

        // 组头一行 + 两条命令各一行；没有卡片边框、没有「运行/调用」前缀
        rule.onAllNodesWithText("正在运行命令", substring = true).assertCountEquals(1)
        rule.onNodeWithTag(V2StreamTags.tool("c1")).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.tool("c2")).assertIsDisplayed()
        rule.onNodeWithText("npm install").assertIsDisplayed()
        rule.onNodeWithText("运行").assertDoesNotExist()
        rule.onNodeWithTag(V2StreamTags.toolBody("c1")).assertDoesNotExist()

        // stdout 逐行跟进：运行中显示最后几行
        rule.onNodeWithTag(V2StreamTags.toolOutputTail("c2")).assertIsDisplayed()
        rule.onNodeWithText("listening on :3000").assertIsDisplayed()
        rule.onNodeWithText("ready in 320ms").assertIsDisplayed()
    }

    @Test
    fun `finished command keeps only the last stdout line and expands on tap`() {
        val ended = System.currentTimeMillis()
        rule.setContent {
            StreamStagesColumn(
                StreamUiSnapshot(
                    stages = listOf(
                        StreamToolGroupStage(
                            id = "group-1",
                            type = StreamStageType.COMMAND,
                            steps = listOf(
                                commandStep(
                                    "c1",
                                    "npm run build",
                                    StreamToolStatus.DONE,
                                    output = "vite v5.0\ntransforming\nbuilt in 1.2s",
                                ),
                                commandStep("c2", "cat package.json", StreamToolStatus.DONE),
                            ),
                            startedAtMs = ended - 3_000L,
                            endedAtMs = ended,
                            open = false,
                        ),
                    ),
                    liveActive = false,
                    runStartedAtMs = ended - 3_000L,
                    runEndedAtMs = ended,
                ),
            )
        }

        // 结束后组收起成一行「运行了 2 条命令」
        rule.onNodeWithText("运行了 2 条命令").assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.tool("c1")).assertDoesNotExist()

        // 展开父级 → 每条只留最后一行 stdout
        rule.onNodeWithTag(V2StreamTags.groupToggle("group-1")).performClick()
        rule.onNodeWithTag(V2StreamTags.tool("c1")).assertIsDisplayed()
        rule.onNodeWithText("built in 1.2s").assertIsDisplayed()
        rule.onNodeWithText("vite v5.0").assertDoesNotExist()
        rule.onNodeWithText("transforming").assertDoesNotExist()
        rule.onNodeWithTag(V2StreamTags.toolBody("c1")).assertDoesNotExist()

        // 再点单条 → 完整输出（深色等宽块）
        rule.onNodeWithTag(V2StreamTags.tool("c1")).performClick()
        rule.onNodeWithTag(V2StreamTags.toolBody("c1")).assertIsDisplayed()
        rule.onNodeWithText("vite v5.0", substring = true).assertIsDisplayed()
    }

    @Test
    fun `tool group uses call wording and completed count`() {
        rule.setContent {
            StreamStagesColumn(
                StreamUiSnapshot(
                    stages = listOf(
                        StreamToolGroupStage(
                            id = "group-t",
                            type = StreamStageType.TOOL,
                            steps = listOf(
                                StreamToolStep(
                                    id = "t1",
                                    name = "read_file",
                                    detail = "src/api.ts",
                                    output = "42 行",
                                    status = StreamToolStatus.DONE,
                                    category = "read",
                                ),
                            ),
                            startedAtMs = 1_000L,
                            endedAtMs = 2_000L,
                            open = false,
                        ),
                    ),
                    liveActive = false,
                    runStartedAtMs = 1_000L,
                    runEndedAtMs = 2_000L,
                ),
            )
        }

        rule.onNodeWithText("调用了 1 个工具").assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.groupToggle("group-t")).performClick()
        // 一行 `read_file src/api.ts`，不再有「调用」前缀
        rule.onNodeWithText("read_file").assertIsDisplayed()
        rule.onNodeWithText("src/api.ts").assertIsDisplayed()
        rule.onNodeWithText("调用").assertDoesNotExist()
    }

    // ------------------------------------------------------------ 阶段交替 / 状态

    @Test
    fun `thought text command and text stages form one continuous timeline`() {
        val ended = System.currentTimeMillis()
        rule.setContent {
            StreamStagesColumn(
                StreamUiSnapshot(
                    stages = listOf(
                        StreamThoughtStage(
                            id = "thought-1",
                            text = "先确认目录。",
                            startedAtMs = ended - 8_000L,
                            endedAtMs = ended - 6_000L,
                            active = false,
                        ),
                        StreamTextStage(id = "text-1", text = "先看一下项目结构。"),
                        StreamToolGroupStage(
                            id = "group-1",
                            type = StreamStageType.COMMAND,
                            steps = listOf(commandStep("c1", "ls apps/", StreamToolStatus.DONE, output = "web")),
                            startedAtMs = ended - 4_000L,
                            endedAtMs = ended - 3_000L,
                            open = false,
                        ),
                        StreamTextStage(id = "text-2", text = "前端在 `apps/web`，用 Vite。"),
                    ),
                    liveActive = false,
                    runStartedAtMs = ended - 8_000L,
                    runEndedAtMs = ended,
                ),
            )
        }

        // 没有「执行过程」折叠块：思考行、正文、命令组、正文依次排在同一条时间线上
        rule.onNodeWithText("执行过程").assertDoesNotExist()
        rule.onNodeWithText("先确认目录。").assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.text("text-1")).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.group("group-1")).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.text("text-2")).assertIsDisplayed()
        rule.onNodeWithText("先看一下项目结构。").assertIsDisplayed()
        rule.onNodeWithText("前端在", substring = true).assertIsDisplayed()
        rule.onNodeWithText("运行了 1 条命令").assertIsDisplayed()

        val thoughtTop = rule.onNodeWithTag(V2StreamTags.REASONING).fetchSemanticsNode().boundsInRoot.top
        val midTop = rule.onNodeWithTag(V2StreamTags.text("text-1")).fetchSemanticsNode().boundsInRoot.top
        val groupTop = rule.onNodeWithTag(V2StreamTags.group("group-1")).fetchSemanticsNode().boundsInRoot.top
        val finalTop = rule.onNodeWithTag(V2StreamTags.text("text-2")).fetchSemanticsNode().boundsInRoot.top
        assertTrue(thoughtTop < midTop)
        assertTrue(midTop < groupTop)
        assertTrue(groupTop < finalTop)
    }

    @Test
    fun `status footer keeps total duration after the run ends`() {
        var snapshot by mutableStateOf(
            StreamUiSnapshot(
                stages = listOf(
                    StreamToolGroupStage(
                        id = "group-1",
                        type = StreamStageType.TOOL,
                        steps = listOf(
                            StreamToolStep(id = "t1", name = "grep", status = StreamToolStatus.RUNNING, category = "other"),
                        ),
                        startedAtMs = System.currentTimeMillis(),
                        open = true,
                    ),
                ),
                liveActive = true,
                runStartedAtMs = System.currentTimeMillis(),
            ),
        )
        rule.setContent { StreamStagesColumn(snapshot) }

        // 进行中不占列表底部：状态在输入框上方的 Working 行
        rule.onNodeWithTag(V2StreamTags.STATUS_FOOTER).assertDoesNotExist()

        rule.runOnIdle {
            val ended = snapshot.runStartedAtMs + 12_000L
            snapshot = StreamUiSnapshot(
                stages = listOf(
                    StreamToolGroupStage(
                        id = "group-1",
                        type = StreamStageType.TOOL,
                        steps = listOf(
                            StreamToolStep(
                                id = "t1",
                                name = "grep",
                                status = StreamToolStatus.DONE,
                                category = "other",
                            ),
                        ),
                        startedAtMs = snapshot.runStartedAtMs,
                        endedAtMs = ended,
                        open = false,
                    ),
                ),
                liveActive = false,
                runStartedAtMs = snapshot.runStartedAtMs,
                runEndedAtMs = ended,
                revision = 2,
            )
        }
        rule.waitForIdle()
        rule.onNodeWithText("共用时 12秒").assertIsDisplayed()
    }

    // ------------------------------------------------------------ Working 状态行

    @Test
    fun `working bar shows shimmer elapsed and stop while running then disappears`() {
        var snapshot by mutableStateOf(
            StreamUiSnapshot(
                stages = listOf(StreamThoughtStage(id = "t1", startedAtMs = 1_000L, active = true)),
                liveActive = true,
                runStartedAtMs = System.currentTimeMillis() - 4_000L,
            ),
        )
        var stops = 0
        rule.setContent {
            StreamWorkingBar(
                stream = snapshot,
                running = snapshot.liveActive,
                stopping = false,
                onStop = { stops++ },
            )
        }

        rule.onNodeWithTag(V2StreamTags.WORKING_BAR).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.WORKING_LABEL).assertIsDisplayed()
        rule.onNodeWithText("Working…").assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.WORKING_STOP).performClick()
        rule.runOnIdle { assertEquals(1, stops) }

        // 运行结束：状态行立即消失
        rule.runOnIdle {
            snapshot = snapshot.copy(
                stages = listOf(StreamThoughtStage(id = "t1", startedAtMs = 1_000L, active = false)),
                liveActive = false,
                runEndedAtMs = System.currentTimeMillis(),
            )
        }
        rule.waitForIdle()
        rule.onNodeWithTag(V2StreamTags.WORKING_BAR).assertDoesNotExist()
    }

    @Test
    fun `working bar reflects stopping state without a second stop button`() {
        rule.setContent {
            StreamWorkingBar(
                stream = StreamUiSnapshot(liveActive = true, runStartedAtMs = 1_000L),
                running = true,
                stopping = true,
                onStop = {},
            )
        }

        rule.onNodeWithText("正在停止…").assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.WORKING_STOP).assertDoesNotExist()
    }

    // ------------------------------------------------------------ 收尾 / 崩溃回归

    @Test
    fun `automatic continuation leaves no event bubble in restored history`() {
        val messages = listOf("text", "team_report", "wake_event", "run_started", "text").mapIndexedNotNull { index, kind ->
            top.qiuli55.flux.mobile.data.TaskMessage(
                id = "message-$index", seq = index + 1, role = "assistant",
                kind = kind, content = "会话进度$index",
            ).toV2Message()
        }
        assertEquals(listOf("会话进度0", "会话进度4"), messages.map { it.text })
        rule.setContent {
            V2ChatScreen(
                chat = chatState(),
                messages = messages,
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
            )
        }

        rule.onNodeWithText("会话进度4").assertExists()
        (1..3).forEach { rule.onNodeWithText("会话进度$it").assertDoesNotExist() }
    }

    @Test
    fun `duplicate message ids do not crash the lazy list`() {
        val duplicate = V2Message(
            role = V2MessageRole.AGENT,
            text = "重复消息",
            time = "12:00",
            id = "dup-id",
        )
        rule.setContent {
            V2ChatScreen(
                chat = chatState(),
                messages = listOf(duplicate, duplicate.copy(text = "重复消息 2")),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
            )
        }

        // 去重后只渲染一份，且不会抛「Key was already used」
        rule.onAllNodesWithText("重复消息").assertCountEquals(1)
        rule.onNodeWithText("重复消息 2").assertDoesNotExist()
    }

    @Test
    fun `finished timeline keeps thought mid text command and final answer in order`() {
        val ended = System.currentTimeMillis()
        val started = ended - 9_000L
        rule.setContent {
            StreamStagesColumn(
                StreamUiSnapshot(
                    stages = listOf(
                        StreamThoughtStage(
                            id = "thought-1",
                            text = "先确认目录。",
                            startedAtMs = started,
                            endedAtMs = started + 2_000L,
                            active = false,
                        ),
                        StreamTextStage(id = "text-1", text = "先看一下项目结构。"),
                        StreamToolGroupStage(
                            id = "group-1",
                            type = StreamStageType.COMMAND,
                            steps = listOf(commandStep("c1", "ls apps/", StreamToolStatus.DONE, output = "web")),
                            startedAtMs = started + 3_000L,
                            endedAtMs = started + 5_000L,
                            open = false,
                        ),
                        StreamTextStage(id = "text-2", text = "前端已启动，结果如下。"),
                    ),
                    liveActive = false,
                    runStartedAtMs = started,
                    runEndedAtMs = ended,
                ),
            )
        }

        // 收尾后时间线仍按发生顺序：思考 → 中途正文 → 命令组 → 最终正文。
        // 不能把最终正文顶到最上面，也不能把中途正文/命令组整段堆到结果下面。
        val thoughtTop = rule.onNodeWithTag(V2StreamTags.REASONING).fetchSemanticsNode().boundsInRoot.top
        val midTop = rule.onNodeWithTag(V2StreamTags.text("text-1")).fetchSemanticsNode().boundsInRoot.top
        val groupTop = rule.onNodeWithTag(V2StreamTags.group("group-1")).fetchSemanticsNode().boundsInRoot.top
        val finalTop = rule.onNodeWithTag(V2StreamTags.text("text-2")).fetchSemanticsNode().boundsInRoot.top
        assertTrue(thoughtTop < midTop)
        assertTrue(midTop < groupTop)
        assertTrue(groupTop < finalTop)

        // 过程保持一行：思考摘要、命令组计数、结束时一行总用时
        rule.onNodeWithText("先确认目录。").assertIsDisplayed()
        rule.onNodeWithText("运行了 1 条命令").assertIsDisplayed()
        rule.onNodeWithText("共用时 9秒").assertIsDisplayed()
    }

    @Test
    fun `chat folds adjacent activity while keeping progress and one settled answer`() {
        val finalAnswer = "前端已启动，状态码 200。"
        val progress = "先看一下项目结构。"
        val user = V2Message(
            role = V2MessageRole.USER,
            text = "你现在是 opencode 吗",
            time = "11:20",
            id = "m-user",
        )
        // 真实任务跑完时最终答复落库的 kind 是 run_finished，正文就是 Agent 的最终回复原文
        val agent = V2Message(
            role = V2MessageRole.AGENT,
            text = "先看一下项目 结构。\n\n$finalAnswer",
            time = "11:35",
            id = "m-final",
            kind = "run_finished",
            runId = "run-1",
        )
        val started = System.currentTimeMillis() - 12_000L
        val finished = StreamUiSnapshot(
            stages = listOf(
                StreamThoughtStage(
                    id = "thought-1",
                    text = "先确认目录。",
                    startedAtMs = started,
                    endedAtMs = started + 2_000L,
                    active = false,
                ),
                StreamTextStage(id = "text-1", text = progress),
                StreamThoughtStage(id = "thought-2", text = "用命令确认。", active = false),
                StreamToolGroupStage(
                    id = "group-1",
                    type = StreamStageType.COMMAND,
                    steps = listOf(commandStep("c1", "ls apps/", StreamToolStatus.DONE, output = "web")),
                    startedAtMs = started + 3_000L,
                    endedAtMs = started + 4_000L,
                    open = false,
                ),
                StreamTextStage(id = "text-2", text = finalAnswer),
            ),
            liveActive = false,
            runStartedAtMs = started,
            runEndedAtMs = started + 12_000L,
            revision = 5,
            runId = "run-1",
            resultMessageId = "m-final",
        )
        val group = finished.toolGroups.single()
        var stream by mutableStateOf(
            finished.copy(
                stages = listOf(
                    finished.stages[0],
                    finished.stages[1],
                    finished.stages[2],
                    group.copy(
                        open = true,
                        endedAtMs = null,
                        steps = listOf(commandStep("c1", "ls apps/", StreamToolStatus.RUNNING)),
                    ),
                ),
                liveActive = true,
                runEndedAtMs = null,
                resultMessageId = "",
            ),
        )
        var messages by mutableStateOf(listOf(user))
        val run = TaskRunSummary(
            runId = "run-1",
            status = "finished",
            durationMs = 12_000L,
            commands = 45,
        )
        rule.setContent {
            V2ChatScreen(
                chat = chatState(),
                messages = messages,
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                stream = stream,
                runSummaries = mapOf("run-1" to run),
                pendingChangeCount = if (stream.liveActive) 0 else 7,
                pendingChangeAdded = 629,
                pendingChangeRemoved = 0,
                onOpenChanges = {},
            )
        }

        val command = rule.onNodeWithTag(V2StreamTags.tool("c1"), useUnmergedTree = true)
        val progressNode = rule.onNodeWithText(progress, useUnmergedTree = true)
        val thoughts = rule.onAllNodesWithTag(V2StreamTags.REASONING, useUnmergedTree = true)
        progressNode.assertIsDisplayed()
        // 聚合模式只显示当前操作，手动展开后可查看原来的思考和命令卡片。
        thoughts.assertCountEquals(0)
        command.assertDoesNotExist()
        val phase = rule.onNodeWithTag("phase-thought-2", useUnmergedTree = true)
        rule.onNodeWithText("正在运行", substring = true, useUnmergedTree = true).assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.STATUS_FOOTER, useUnmergedTree = true).assertDoesNotExist()
        assertTrue(progressNode.fetchSemanticsNode().boundsInRoot.top <
            phase.fetchSemanticsNode().boundsInRoot.top)
        phase.performSemanticsAction(SemanticsActions.OnClick)
        command.assertIsDisplayed()
        rule.onAllNodesWithTag(V2StreamTags.REASONING, useUnmergedTree = true).assertCountEquals(1)
        phase.performSemanticsAction(SemanticsActions.OnClick)
        command.assertDoesNotExist()

        rule.runOnIdle {
            messages = listOf(user, agent)
            stream = finished.copy(revision = 6)
        }
        command.assertDoesNotExist()
        // 收尾后仍可展开聚合阶段回看思考和命令，不再提供密度切换。
        rule.onNodeWithText("用命令确认。", useUnmergedTree = true).assertDoesNotExist()
        progressNode.assertIsDisplayed()
        rule.onNodeWithText("聚合").assertDoesNotExist()
        rule.onNodeWithText("详细").assertDoesNotExist()
        rule.onNodeWithText("极简").assertDoesNotExist()
        phase.performSemanticsAction(SemanticsActions.OnClick)
        // 展开后内容变高，先滚回列表底部，让最终答复回到改动卡片上方。
        rule.onNodeWithTag(V2ChatTags.MESSAGE_LIST).performTouchInput { swipeUp() }
        rule.onNodeWithText("用命令确认。", useUnmergedTree = true).assertIsDisplayed()
        rule.onAllNodesWithText(progress, useUnmergedTree = true).assertCountEquals(1)
        rule.onAllNodesWithText(finalAnswer, useUnmergedTree = true).assertCountEquals(1)
        rule.onNodeWithText("最终回复", useUnmergedTree = true).assertDoesNotExist()
        val answerTop = rule.onNodeWithText(finalAnswer, useUnmergedTree = true)
            .fetchSemanticsNode().boundsInRoot.top
        val cardTop = rule.onNodeWithText("7 个文件改动待审核", useUnmergedTree = true)
            .fetchSemanticsNode().boundsInRoot.top
        assertTrue(progressNode.fetchSemanticsNode().boundsInRoot.top < answerTop)
        assertTrue(answerTop < cardTop)
        rule.onAllNodesWithText("12秒", substring = true, useUnmergedTree = true).assertCountEquals(1)
        rule.onNodeWithText("复制正文", useUnmergedTree = true).performClick()
        val clipboard = RuntimeEnvironment.getApplication().getSystemService(ClipboardManager::class.java)
        assertEquals(finalAnswer, clipboard.primaryClip?.getItemAt(0)?.text)
    }

    // ------------------------------------------------------------ 连接状态

    @Test
    fun `reconnecting shows inline status without blocking content`() {
        rule.setContent {
            StreamStatusRow(
                stream = StreamUiSnapshot(connection = StreamConnection.RECONNECTING),
                onRetry = {},
            )
        }

        rule.onNodeWithTag(V2StreamTags.STATUS).assertIsDisplayed()
        rule.onNodeWithText("连接中断，正在重连…").assertIsDisplayed()
    }

    @Test
    fun `terminal error offers retry`() {
        var retries = 0
        rule.setContent {
            StreamStatusRow(
                stream = StreamUiSnapshot(
                    connection = StreamConnection.FAILED,
                    terminalError = "模型超时",
                ),
                onRetry = { retries++ },
            )
        }

        rule.onNodeWithText("生成中断：模型超时").assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.RETRY).performClick()
        rule.runOnIdle { assertEquals(1, retries) }
    }

    @Test
    fun `cancelled stream shows stopped status without retry`() {
        rule.setContent {
            StreamStatusRow(
                stream = StreamUiSnapshot(cancelled = true),
                onRetry = {},
            )
        }

        rule.onNodeWithText("已停止生成").assertIsDisplayed()
        rule.onNodeWithTag(V2StreamTags.RETRY).assertDoesNotExist()
    }

    // ------------------------------------------------------------ 自动跟随

    @Test
    fun `auto scroll follows at bottom and pauses after user drags up`() {
        val streamState = mutableStateOf(textSnapshot("第一段回答", revision = 1))
        rule.setContent {
            V2ChatScreen(
                chat = chatState(),
                messages = history(30),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                stream = streamState.value,
            )
        }

        // 一直在底部：流式继续时不出现「回到最新」
        rule.onNodeWithTag(V2StreamTags.JUMP_TO_BOTTOM).assertDoesNotExist()
        rule.runOnIdle {
            streamState.value = textSnapshot("第一段回答，继续输出更多内容。", revision = 2)
        }
        rule.waitForIdle()
        rule.onNodeWithTag(V2StreamTags.JUMP_TO_BOTTOM).assertDoesNotExist()

        // 用户向上拖动：立即停止跟随，浮出「回到最新」
        rule.onNodeWithTag(V2ChatTags.MESSAGE_LIST).performTouchInput { swipeDown() }
        rule.waitForIdle()
        rule.onNodeWithTag(V2StreamTags.JUMP_TO_BOTTOM).assertIsDisplayed()

        // 阅读期间新内容到达：只提示「有新内容」，绝不把用户拽回底部
        rule.runOnIdle {
            streamState.value = textSnapshot("第一段回答，继续输出更多内容。新到达的一段。", revision = 3)
        }
        rule.waitForIdle()
        rule.onNodeWithTag(V2StreamTags.JUMP_TO_BOTTOM).assertIsDisplayed()
        rule.onNodeWithText("有新内容").assertIsDisplayed()

        // 点一下恢复跟随，按钮消失
        rule.onNodeWithTag(V2StreamTags.JUMP_TO_BOTTOM).performClick()
        rule.waitForIdle()
        rule.onNodeWithTag(V2StreamTags.JUMP_TO_BOTTOM).assertDoesNotExist()
    }

    // ------------------------------------------------------------ 停止按钮

    @Test
    fun `stop button fires once, ignores double tap and is disabled while stopping`() {
        var stops = 0
        var stopping by mutableStateOf(false)
        rule.setContent {
            ChatSendButton(
                running = true,
                sendEnabled = false,
                stopping = stopping,
                onSend = {},
                onStop = { stops++ },
            )
        }

        rule.onNodeWithTag(V2ComposerTags.SEND).performClick()
        rule.onNodeWithTag(V2ComposerTags.SEND).performClick()
        rule.runOnIdle { assertEquals(1, stops) }

        rule.runOnIdle { stopping = true }
        rule.onNodeWithTag(V2ComposerTags.SEND).assertIsNotEnabled()
    }

    @Test
    fun `main button switches from send to stop then idle and stopping`() {
        var sends = 0
        var stops = 0
        var running by mutableStateOf(false)
        var sendEnabled by mutableStateOf(true)
        var stopping by mutableStateOf(false)
        rule.setContent {
            ChatSendButton(
                running = running,
                sendEnabled = sendEnabled,
                stopping = stopping,
                onSend = { sends++ },
                onStop = { stops++ },
            )
        }

        rule.onNodeWithTag(V2ComposerTags.SEND).performClick()
        rule.runOnIdle {
            assertEquals(1, sends)
            assertEquals(0, stops)
            sendEnabled = false
            running = true
        }
        rule.onNodeWithTag(V2ComposerTags.SEND).performClick()
        rule.runOnIdle {
            assertEquals(1, stops)
            running = false
        }
        rule.onNodeWithTag(V2ComposerTags.SEND).assertIsNotEnabled()
        rule.runOnIdle {
            sendEnabled = true
            stopping = true
        }
        rule.onNodeWithTag(V2ComposerTags.SEND).assertIsNotEnabled()
        rule.runOnIdle {
            assertEquals(1, sends)
            assertEquals(1, stops)
        }
    }
}
