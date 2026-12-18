package top.qiuli55.flux.mobile.ui.v2

import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.TaskStreamEvent

class WorkPhaseTest {
    @Test
    fun mixedAgentToolsRespectCommentaryAndReplay() {
        val reducer = TaskStreamReducer { 1000L }
        fun emit(seq: Int, kind: String, name: String, id: String, status: String = "started") {
            reducer.apply(TaskStreamEvent(seq = seq, type = "run_event", data = buildJsonObject {
                put("run_id", "r")
                put("kind", kind)
                put("name", name)
                put("call_id", id)
                put("status", status)
                if (kind == "text") {
                    put("text", name)
                    put("phase", "commentary")
                }
            }))
        }
        emit(1, "tool", "functions.exec_command", "a")
        emit(2, "tool", "Read", "b")
        emit(3, "tool", "mcp__flux__workspace_read", "c")
        emit(3, "tool", "mcp__flux__workspace_read", "c")
        emit(4, "text", "找到了原因。", "")
        emit(5, "tool", "functions.exec_command", "a", "failed")
        emit(6, "tool", "apply_patch", "d")
        val phases = workPhases(reducer.flush().turnOutput().process.stages.timelineRows())
        assertEquals(3, phases.size)
        assertEquals(listOf("a", "b", "c"), phases.first().tools.map { it.id })
        assertEquals("a", phases.first().failures.single().id)
        assertEquals("找到了原因。", phases[1].message?.text)
        assertEquals("编辑", phases.last().running.single().activity())
    }

    @Test
    fun hundredsOfAlternatingStepsKeepAllDetailsAndOneSummary() {
        val stages = (1..100).flatMap { n ->
            listOf(StreamThoughtStage("t$n"), StreamToolGroupStage("g$n", StreamStageType.TOOL,
                listOf(StreamToolStep("s$n", "read_file", output = "line$n", status = StreamToolStatus.DONE))))
        }
        val phase = workPhases(stages.timelineRows()).single()
        assertEquals(100, phase.thoughts.size)
        assertEquals("line100", phase.tools.last().output)
        assertTrue(phase.summary.contains("读取 100 次"))
    }

    @Test
    fun nativeSdkAliasesAndUnknownNames() {
        mapOf("Bash" to "命令", "run_shell_command" to "命令", "Grep" to "搜索",
            "view_file" to "读取", "functions.readFile" to "读取", "MultiEdit" to "编辑",
            "fileChange" to "编辑", "mcp__vendor__custom" to "工具调用").forEach { (name, kind) ->
            assertEquals(kind, StreamToolStep("1", name, category = "other").activity())
        }
        assertEquals("命令", StreamToolStep("2", "Read", category = "command").activity())
        assertTrue(workPhases(listOf(StreamTextStage("1", "纯文本")).timelineRows()).single().tools.isEmpty())
    }
}
