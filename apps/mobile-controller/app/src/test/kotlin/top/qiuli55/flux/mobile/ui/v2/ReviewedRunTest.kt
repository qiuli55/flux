package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.ConversationQueue
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.Run
import top.qiuli55.flux.mobile.data.RunTarget
import top.qiuli55.flux.mobile.data.StopResult
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.TaskRunSummary
import top.qiuli55.flux.mobile.data.WaitingMessage
import top.qiuli55.flux.mobile.data.canChange
import top.qiuli55.flux.mobile.data.changeReviewedQueue
import top.qiuli55.flux.mobile.data.stopReviewedRun
import top.qiuli55.flux.mobile.ui.tasks.TaskDetailUiState
import top.qiuli55.flux.mobile.ui.tasks.withCancelConfirmed
import java.util.concurrent.CopyOnWriteArrayList

class ReviewedRunTest {
    private val task = Task(id = "alpha", status = "running", runId = "old", description = "核对账单")
    private val target = RunTarget("alpha", "old")
    private val row = WaitingMessage(7, "queue", "queued", true, "mine")
    private val queue = ConversationQueue(true, listOf(row))
    private val active = """{"id":"alpha","status":"running","run_id":"old"}"""
    private val running = """{"run_id":"old","task_id":"alpha","status":"running"}"""
    private val cancelled = running.replace("running", "cancelled")
    private val pending = """{"supported":true,"items":[{"seq":7,"mode":"queue","state":"queued","withdrawable":true,"client_message_id":"mine"}]}"""

    private fun ok(data: String) = MockResponse().setBody("""{"success":true,"data":$data}""")
    private fun unavailable() = MockResponse().setResponseCode(503).setHeader("Retry-After", "0")
    private fun exercise(
        responses: List<MockResponse>,
        writes: List<String>,
        test: suspend (FluxApi) -> Unit,
    ) {
        for (prefix in listOf("", "/api/devices/example/p")) {
            MockWebServer().use { server ->
                val seen = CopyOnWriteArrayList<String>()
                server.dispatcher = object : Dispatcher() {
                    override fun dispatch(request: RecordedRequest): MockResponse {
                        val index = seen.size
                        seen.add("${request.method} ${request.path}")
                        return responses.getOrNull(index)?.clone() ?: MockResponse().setResponseCode(409)
                    }
                }
                server.start()
                val api = FluxApi(ConnectionConfig(server.url("$prefix/").toString(), "fixture"))
                runBlocking { test(api) }
                assertEquals(responses.size, seen.size)
                assertEquals(writes.map { it.replace(" /", " $prefix/api/v1/") }, seen.filterNot { it.startsWith("GET ") })
                assertTrue(seen.all { it.contains(" $prefix/api/v1/") })
            }
        }
    }

    @Test fun usesServerRunIdsAndKeepsLegacyCachesReadable() {
        assertEquals("old", Json.decodeFromString<Run>(running).runId)
        assertEquals("old", Json.decodeFromString<Run>(running.replace("run_id", "runId")).runId)
        assertNull(RunTarget.running(task.copy(origin = "assistant")))
        assertNull(RunTarget.running(task.copy(status = "completed")))
        for (bad in listOf("", "..", "../next", "next/interrupt", "%2e", "a?", "a#", "a b", "a\nb")) {
            assertNull(RunTarget.running(task.copy(id = bad)))
            assertNull(RunTarget.running(task.copy(runId = bad)))
        }
    }

    @Test fun noWriteIfTaskRunWorkspaceOrOwnerChangedDuringConfirmation() {
        exercise(emptyList(), emptyList()) {
            assertEquals(StopResult.CHANGED, it.stopReviewedRun(target) { false })
        }
        for (other in listOf(active.replace("old", "next"), active.replace("alpha", "beta"))) {
            exercise(listOf(ok(other)), emptyList()) {
                assertEquals(StopResult.CHANGED, it.stopReviewedRun(target) { true })
            }
        }
        for (other in listOf(running.replace("old", "next"), running.replace("alpha", "beta"))) {
            exercise(listOf(ok(active), ok(other)), emptyList()) {
                assertEquals(StopResult.CHANGED, it.stopReviewedRun(target) { true })
            }
        }
        exercise(listOf(ok(active), ok(running)), emptyList()) {
            var visible = 0
            assertEquals(StopResult.CHANGED, it.stopReviewedRun(target) { ++visible < 3 })
        }
        exercise(listOf(MockResponse().setResponseCode(403)), emptyList()) {
            assertEquals(StopResult.NOT_SENT, it.stopReviewedRun(target) { true })
        }
    }

    @Test fun terminalStatusIsAuthoritativeEvenAfterATap() {
        for ((status, result) in mapOf(
            "cancelled" to StopResult.STOPPED, "completed" to StopResult.FINISHED,
            "failed" to StopResult.FAILED, "timeout" to StopResult.FAILED,
            "interrupted" to StopResult.FAILED, "cancelling" to StopResult.PENDING,
        )) {
            val receipt = running.replace("running", status)
            exercise(listOf(ok(active), ok(receipt)), emptyList()) {
                assertEquals(result, it.stopReviewedRun(target) { true })
            }
            exercise(listOf(ok(active), ok(running), ok(receipt)), listOf("POST /dsh/runs/old/interrupt")) {
                assertEquals(result, it.stopReviewedRun(target) { true })
            }
            assertEquals(status == "cancelled", TaskDetailUiState().withCancelConfirmed(task.copy(status = status)).notice == "已停止")
        }
    }

    @Test fun missingOrWrongReceiptRechecksOnlyTheOriginalRunOnce() {
        for (bad in listOf(unavailable(), ok(cancelled.replace("old", "new")), ok(cancelled.replace("alpha", "beta")))) {
            exercise(listOf(ok(active), ok(running), bad, ok(running)), listOf("POST /dsh/runs/old/interrupt")) {
                assertEquals(StopResult.UNKNOWN, it.stopReviewedRun(target) { true })
            }
        }
        exercise(listOf(ok(active), ok(running), unavailable(), ok(cancelled)), listOf("POST /dsh/runs/old/interrupt")) {
            assertEquals(StopResult.STOPPED, it.stopReviewedRun(target) { true })
        }
    }

    @Test fun withdrawalNeverTargetsTheNextMessageOrTheRunningTask() {
        exercise(listOf(ok(pending), ok("""{"withdrawn":true}""")), listOf("DELETE /tasks/alpha/pending/7")) {
            assertEquals("已撤回这条消息", it.changeReviewedQueue(task, queue, 7))
        }
        for (changed in listOf(pending.replace("mine", "other"), pending.replace("queued", "claimed"), pending.replace("7", "8"))) {
            exercise(listOf(ok(changed)), emptyList()) {
                assertTrue(it.changeReviewedQueue(task, queue, 7).contains("已变化"))
            }
        }
        exercise(listOf(ok(pending), unavailable()), listOf("DELETE /tasks/alpha/pending/7")) {
            assertTrue(it.changeReviewedQueue(task, queue, 7).contains("待确认"))
        }
    }

    @Test fun aQueueWideResumeRequiresTheSamePausedSetAndAConfirmedReceipt() {
        val paused = queue.copy(items = listOf(row.copy(state = "paused")))
        val finished = task.copy(status = "cancelled")
        assertFalse(paused.canChange(null, task))
        assertFalse(paused.canChange(null, finished.copy(modelSource = "flux")))
        val finalTask = active.replace("running", "cancelled")
        val held = pending.replace("queued", "paused")
        exercise(listOf(ok(finalTask), ok(held.replace("mine", "other"))), emptyList()) {
            assertTrue(it.changeReviewedQueue(finished, paused, null).contains("已变化"))
        }
        for (value in listOf("true", "false", "\"true\"")) {
            exercise(listOf(ok(finalTask), ok(held), ok("""{"resumed":$value}""")), listOf("POST /tasks/alpha/pending/resume")) {
                assertEquals(value == "true", it.changeReviewedQueue(finished, paused, null) == "已恢复队列")
            }
        }
    }

    @Test fun queueReadsCanFailBeforeDispatchAndLostResumeIsNeverReplayed() {
        val denied = MockResponse().setResponseCode(403)
        exercise(listOf(denied), emptyList()) {
            assertTrue(it.changeReviewedQueue(task, queue, 7).contains("未发送操作"))
        }
        val paused = queue.copy(items = listOf(row.copy(state = "paused")))
        val finished = task.copy(status = "cancelled")
        val finalTask = active.replace("running", "cancelled")
        val held = pending.replace("queued", "paused")
        exercise(listOf(ok(finalTask), denied), emptyList()) {
            assertTrue(it.changeReviewedQueue(finished, paused, null).contains("未发送操作"))
        }
        exercise(listOf(ok(finalTask), ok(held), unavailable()), listOf("POST /tasks/alpha/pending/resume")) {
            assertTrue(it.changeReviewedQueue(finished, paused, null).contains("待确认"))
        }
    }

    @Test fun workPanelOnlyIncludesCurrentConversationAndVerifiedChildren() {
        val messages = listOf(
            V2Message(V2MessageRole.AGENT, "已委派", "", id = "x", delegatedTaskId = "alpha"),
            V2Message(V2MessageRole.USER, "看看另一项", "", id = "y", delegatedTaskId = "outside"),
            V2Message(V2MessageRole.AGENT, "已委派", "", id = "z", delegatedTaskId = "alpha"),
        )
        val parent = Task(id = "root", origin = "assistant")
        val other = task.copy(id = "outside")
        val child = conversationWork(parent, messages, listOf(task, other), emptyList(), queue, emptyMap())
        assertTrue(child.includes(target))
        assertEquals(listOf("alpha"), child.children.map { it.id })
        assertEquals(1, child.liveCount)
        val history = listOf(
            TaskRunSummary("first", "alpha", status = "completed"),
            TaskRunSummary("foreign", "outside", status = "completed"),
            TaskRunSummary("old", "alpha", status = "running"),
        )
        val own = conversationWork(task, messages, listOf(task, other), history, queue, mapOf("mine" to "跟进"))
        assertEquals(listOf("first"), own.history.map { it.runId })
        assertTrue(own.children.isEmpty())
        assertEquals(2, own.liveCount)
        assertEquals("跟进", own.queueLabel(row))
        assertFalse(ReviewedWork.Stop(target, "old").current(own.copy(task = task.copy(runId = "next"), current = null)))
        assertFalse(ReviewedWork.Withdraw(row, "跟进").current(own.copy(queue = ConversationQueue())))
        assertNull(own.copy(current = history.last().copy(status = "completed")).target)
    }
}
