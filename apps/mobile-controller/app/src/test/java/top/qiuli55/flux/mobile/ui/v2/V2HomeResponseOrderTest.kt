package top.qiuli55.flux.mobile.ui.v2

import android.os.Looper
import androidx.lifecycle.viewModelScope
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.test.StandardTestDispatcher
import kotlinx.coroutines.test.resetMain
import kotlinx.coroutines.test.setMain
import kotlinx.coroutines.withTimeout
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxEnv
import top.qiuli55.flux.mobile.data.SettingsStore
import top.qiuli55.flux.mobile.ui.tasks.TaskDetailViewModel

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33])
@OptIn(ExperimentalCoroutinesApi::class)
class V2HomeResponseOrderTest {
    private val dispatcher = StandardTestDispatcher()
    private val server = MockWebServer()
    private val agentGate = CountDownLatch(1)
    private val decisionGate = CountDownLatch(1)
    private val decisions = AtomicInteger()
    private val creates = AtomicInteger()
    private val deletes = AtomicInteger()
    private val snapshotTaken = CountDownLatch(1)
    private val resumeOldList = CountDownLatch(1)
    private var detail: TaskDetailViewModel? = null
    @Volatile private var wrongTask = false
    @Volatile private var receiptId = "now"
    private val detailReads = AtomicInteger()
    private val firstEvents = AtomicInteger()
    private val resumedEvents = AtomicInteger()
    private val directStreams = AtomicInteger()
    private val blockedMessages = CountDownLatch(1)
    private val releaseMessages = CountDownLatch(1)
    @Volatile private var nextMessagesError = 0
    @Volatile private var holdNextList = false
    @Volatile private var deleted = false
    @Volatile private var decisionPending = false
    private val agentRequests = AtomicInteger()
    private val taskRequests = AtomicInteger()
    private val dshRequests = AtomicInteger()
    private val agentReturned = CountDownLatch(1)
    private lateinit var base: String
    private lateinit var vm: V2AppViewModel
    @Volatile private var agentError = 0
    @Volatile private var failTasks = false

    @Before
    fun setup() {
        Dispatchers.setMain(dispatcher)
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                fun success(json: String) = MockResponse().setBody("""{"success":true,"data":$json}""")
                return when (request.path?.substringAfter("/api/v1/")) {
                    "tasks" -> {
                        if (request.method == "POST") {
                            creates.incrementAndGet()
                            return success("""{"id":"created","agent_id":"one","description":"新对话","status":"queued"}""")
                        }
                        taskRequests.incrementAndGet()
                        if (deleted) return success("[]")
                        val captured = decisionPending
                        if (holdNextList) {
                            holdNextList = false
                            snapshotTaken.countDown()
                            if (!resumeOldList.await(12, TimeUnit.SECONDS)) return MockResponse().setResponseCode(504)
                        }
                        if (captured) success(
                            """[{"id":"task","agent_id":"one","description":"验收","status":"waiting_for_user_decision","pending_decision":{"id":"now","status":"pending"}}]""",
                        )
                        else if (failTasks) MockResponse().setResponseCode(502)
                        else success("""[{"id":"task","agent_id":"one","description":"验收","status":"running"}]""")
                    }
                    "tasks/task/events?after_seq=0" -> {
                        firstEvents.incrementAndGet()
                        success("""[{"seq":1,"type":"assistant_delta","data":{"text":"前"}}]""")
                    }
                    "tasks/task/events?after_seq=1" -> {
                        resumedEvents.incrementAndGet()
                        success("""[{"seq":2,"type":"assistant_delta","data":{"text":"后"}}]""")
                    }
                    "tasks/task/stream?after_seq=0" -> {
                        directStreams.incrementAndGet()
                        MockResponse().setHeader("Content-Type", "text/event-stream")
                            .setBody("data: " + """{"seq":1,"type":"assistant_delta","data":{"text":"直连"}}""" + "\n\n")
                    }
                    "tasks/task/messages?limit=60" -> {
                        val code = nextMessagesError
                        if (code == 0) return success("[]")
                        nextMessagesError = 0
                        blockedMessages.countDown()
                        if (!releaseMessages.await(12, TimeUnit.SECONDS)) return MockResponse().setResponseCode(504)
                        MockResponse().setResponseCode(code).setBody("""{"message":"消息暂时不可用"}""")
                    }
                    "tasks/task/runs?limit=20", "workspace/changes?task_id=task" -> success("[]")
                    "tasks/task/pending" -> success("""{"supported":true,"items":[]}""")
                    "tasks/task" -> {
                        if (request.method == "GET") {
                            detailReads.incrementAndGet()
                            return if (decisionPending) success(
                                """{"id":"task","agent_id":"one","description":"验收","status":"waiting_for_user_decision","pending_decision":{"id":"now","status":"pending"}}""",
                            ) else success("""{"id":"task","agent_id":"one","description":"验收","status":"running"}""")
                        }
                        if (request.method != "DELETE") return MockResponse().setResponseCode(405)
                        deleted = true
                        deletes.incrementAndGet()
                        success("{}")
                    }
                    "tasks/task/decisions/choose" -> {
                        decisions.incrementAndGet()
                        if (!decisionGate.await(12, TimeUnit.SECONDS)) return MockResponse().setResponseCode(504)
                        if (wrongTask) return success(
                            """{"task":{"id":"different","agent_id":"one","description":"其他","status":"running"}}""",
                        )
                        val allowed = request.body.readUtf8().contains("\"action\":\"choose\"")
                        val decision = if (allowed) {
                            """{"id":"$receiptId","status":"resolved","chosen":"允许"}"""
                        } else {
                            """{"id":"$receiptId","status":"rejected","chosen":null}"""
                        }
                        if (receiptId == "now") decisionPending = false
                        success("""{"task":{"id":"task","agent_id":"one","description":"验收","status":"running"},"decision":$decision}""")
                    }
                    "agents" -> {
                        agentRequests.incrementAndGet()
                        if (!agentGate.await(10, TimeUnit.SECONDS)) return MockResponse().setResponseCode(504)
                        agentReturned.countDown()
                        if (agentError != 0) MockResponse().setResponseCode(agentError)
                        else success("""[{"id":"one","spec":{"name":"Agent A","runtime":"dsh","model":"own-model"}}]""")
                    }
                    "dsh/status" -> {
                        dshRequests.incrementAndGet()
                        MockResponse().setResponseCode(503)
                    }
                    else -> MockResponse().setResponseCode(404)
                }
            }
        }
        base = server.url("/api/devices/a/p").toString()
        FluxEnv.installSettingsForTest(SettingsStore(RuntimeEnvironment.getApplication()))
        FluxEnv.installForTest(
            read = { null }, save = { _, _ -> false }, expire = {}, refresh = { it }, checkAccess = {},
        )
        runBlocking { FluxEnv.settings.save(base, "") }
    }

    private fun start() {
        vm = V2AppViewModel(startupConfig = { ConnectionConfig(base, "fixture") })
    }

    private fun awaitCondition(ready: () -> Boolean) {
        val end = System.nanoTime() + TimeUnit.SECONDS.toNanos(4)
        do {
            dispatcher.scheduler.runCurrent()
            shadowOf(Looper.getMainLooper()).idle()
            if (ready()) return
            Thread.sleep(5)
        } while (System.nanoTime() < end)
        fail("Timeout, task calls=${taskRequests.get()}, Agent calls=${agentRequests.get()}, loaded=${if (::vm.isInitialized) vm.state.value.conversationsLoaded else "detail"}")
    }

    @After
    fun teardown() {
        resumeOldList.countDown()
        releaseMessages.countDown()
        decisionGate.countDown()
        agentGate.countDown()
        try {
            val job = if (::vm.isInitialized) {
                vm.showDevices()
                requireNotNull(vm.viewModelScope.coroutineContext[Job]).also { it.cancel() }
            } else null
            val detailJob = detail?.viewModelScope?.coroutineContext?.get(Job)
            detailJob?.cancel()
            if (job != null) awaitCondition { job.isCompleted }
            if (detailJob != null) awaitCondition { detailJob.isCompleted }
            dispatcher.scheduler.runCurrent()
        } finally {
            try {
                server.shutdown()
            } finally {
                Dispatchers.resetMain()
            }
        }
    }

    @Test
    fun completedListIsReadableWhileAgentsAreBlockedAndDoesNotRequireDsh() {
        start()
        awaitCondition { vm.state.value.conversationsLoaded && agentRequests.get() == 1 }
        assertEquals("验收", vm.state.value.conversations.single().title)
        assertFalse(vm.state.value.refreshing)
        assertTrue(vm.state.value.agents.isEmpty())
        agentGate.countDown()
        awaitCondition { vm.state.value.agents.isNotEmpty() }
        assertEquals(1, vm.state.value.agents.single().running)
        assertEquals(0, dshRequests.get())
        assertEquals(1, taskRequests.get())
    }

    @Test
    fun switchingAwayWhileAgentsAreBlockedDropsLateDirectory() {
        start()
        awaitCondition { vm.state.value.conversationsLoaded && agentRequests.get() == 1 }
        vm.showDevices()
        agentGate.countDown()
        awaitCondition { agentReturned.count == 0L }
        assertEquals(V2Boot.LOGIN, vm.state.value.boot)
        assertTrue(vm.state.value.tasks.isEmpty())
        assertTrue(V2Registry.agents.isEmpty())
        assertTrue(V2Registry.devices.isEmpty())
    }

    @Test
    fun anotherApprovalCannotSlipInBeforeTheFirstCoroutineStarts() {
        agentGate.countDown()
        decisionPending = true
        start()
        awaitCondition { vm.state.value.tasks.singleOrNull()?.currentDecisionId() == "now" }
        vm.rejectDecision("task", "now")
        vm.rejectDecision("task", "now")
        awaitCondition { decisions.get() >= 1 }
        decisionGate.countDown()
        awaitCondition {
            vm.state.value.busyAction == null && vm.state.value.tasks.singleOrNull()?.currentDecisionId() == null
        }
        assertEquals(1, decisions.get())
        vm.rejectDecision("task", "now")
        awaitCondition { vm.state.value.notice == "审批已更新，请核对最新请求" }
        assertEquals(1, decisions.get())
    }

    @Test
    fun switchingAwayDuringDecisionDoesNotWriteBackToLogin() {
        agentGate.countDown()
        decisionPending = true
        start()
        awaitCondition { vm.state.value.tasks.singleOrNull()?.currentDecisionId() == "now" }
        val owner = requireNotNull(vm.viewModelScope.coroutineContext[Job])
        val previous = owner.children.toSet()
        vm.rejectDecision("task", "now")
        awaitCondition { decisions.get() == 1 }
        val pending = owner.children.filterNot { it in previous }.toList()
        assertTrue(pending.isNotEmpty())
        vm.showDevices()
        decisionGate.countDown()
        awaitCondition { pending.all { it.isCompleted } }
        assertEquals(V2Boot.LOGIN, vm.state.value.boot)
        assertNull(vm.state.value.busyAction)
        assertNull(vm.state.value.notice)
        assertNull(vm.state.value.error)
        assertTrue(vm.state.value.tasks.isEmpty())
    }

    @Test
    fun stalePollCannotReopenAnAlreadyAnsweredDecision() {
        agentGate.countDown()
        decisionGate.countDown()
        decisionPending = true
        start()
        awaitCondition { vm.state.value.tasks.singleOrNull()?.currentDecisionId() == "now" }
        holdNextList = true
        vm.refreshTasks(quiet = true)
        awaitCondition { snapshotTaken.count == 0L }
        vm.rejectDecision("task", "now")
        awaitCondition { decisions.get() == 1 && vm.state.value.busyAction == null }
        resumeOldList.countDown()
        awaitCondition { taskRequests.get() >= 3 && vm.state.value.tasks.singleOrNull()?.status == "running" }
        vm.rejectDecision("task", "now")
        awaitCondition { vm.state.value.notice == "审批已更新，请核对最新请求" }
        assertEquals(1, decisions.get())
    }

    @Test
    fun differentTaskInApprovalResponseCannotReportSuccess() {
        agentGate.countDown()
        decisionGate.countDown()
        decisionPending = true
        wrongTask = true
        start()
        awaitCondition { vm.state.value.tasks.singleOrNull()?.currentDecisionId() == "now" }
        vm.rejectDecision("task", "now")
        awaitCondition { taskRequests.get() >= 2 && vm.state.value.busyAction == null }
        assertEquals("审批响应与当前任务不符，请刷新后核对", vm.state.value.error)
        assertNull(vm.state.value.notice)
        assertEquals("now", vm.state.value.tasks.single().currentDecisionId())
    }

    @Test
    fun createAndDeleteReserveTheActionEvenBeforeMainDispatches() {
        agentGate.countDown()
        start()
        awaitCondition { vm.state.value.tasks.singleOrNull()?.id == "task" }
        val opens = mutableListOf<String>()
        repeat(2) { vm.createTask("新对话", "one") { opens += it } }
        assertEquals("create", vm.state.value.busyAction)
        awaitCondition { opens.isNotEmpty() && vm.state.value.busyAction == null }
        assertEquals(listOf("created"), opens)
        assertEquals(1, creates.get())
        val results = mutableListOf<String>()
        repeat(2) { vm.deleteConversation("task") { results += it } }
        assertEquals("delete:task", vm.state.value.busyAction)
        awaitCondition { results.size == 2 && vm.state.value.busyAction == null }
        assertEquals(listOf("有操作正在进行，稍后再试", ""), results)
        assertEquals(1, deletes.get())
        assertTrue(vm.state.value.tasks.isEmpty())
    }

    @Test
    fun noHiddenReadsAndResumeUsesTheLastReceivedSequence() {
        val chat = TaskDetailViewModel("task").also { detail = it }
        val first = chat.viewModelScope.launch { chat.observePage(chat = true) }
        awaitCondition { chat.state.value.task != null && chat.state.value.stream.liveText == "前" }
        first.cancel()
        awaitCondition { first.isCompleted }
        assertFalse(chat.state.value.stream.liveActive)
        val reads = detailReads.get()
        dispatcher.scheduler.advanceTimeBy(10_000)
        dispatcher.scheduler.runCurrent()
        assertEquals(reads, detailReads.get())
        assertEquals(0, resumedEvents.get())
        chat.viewModelScope.launch { chat.observePage(chat = true) }
        awaitCondition { chat.state.value.stream.liveText == "前后" && detailReads.get() > reads }
        assertEquals(1, firstEvents.get())
        assertEquals(1, resumedEvents.get())
        assertEquals(0, directStreams.get())
        assertEquals(0, creates.get() + decisions.get())
    }

    @Test
    fun overlappingPagesKeepTheirReadersUntilTheLastOneLeaves() {
        val chat = TaskDetailViewModel("task").also { detail = it }
        val first = chat.viewModelScope.launch { chat.observePage(chat = true) }
        val second = chat.viewModelScope.launch { chat.observePage(chat = true) }
        awaitCondition { chat.state.value.task != null && chat.state.value.stream.liveText == "前" }
        first.cancel()
        awaitCondition { first.isCompleted }
        dispatcher.scheduler.advanceTimeBy(300)
        awaitCondition { chat.state.value.stream.liveText == "前后" }
        second.cancel()
        awaitCondition { second.isCompleted }
        assertFalse(chat.state.value.stream.liveActive)
        assertEquals(1, firstEvents.get())
        assertEquals(1, resumedEvents.get())
    }

    @Test
    fun directSseFlushesBufferedTextWithoutAConstantTimer() {
        runBlocking { FluxEnv.settings.save(server.url("/").toString().trimEnd('/'), "") }
        val chat = TaskDetailViewModel("task").also { detail = it }
        val page = chat.viewModelScope.launch { chat.observePage(chat = true) }
        awaitCondition { directStreams.get() > 0 && chat.state.value.task != null }
        awaitCondition {
            dispatcher.scheduler.advanceTimeBy(34)
            chat.state.value.stream.liveText == "直连"
        }
        page.cancel()
        awaitCondition { page.isCompleted }
        val before = server.requestCount
        dispatcher.scheduler.advanceTimeBy(12_000)
        dispatcher.scheduler.runCurrent()
        assertEquals(before, server.requestCount)
        assertEquals("直连", chat.state.value.stream.liveText)
    }

    @Test
    fun detailRequestFailureIsRecoverableWithoutCancellingTheScreen() {
        nextMessagesError = 503
        releaseMessages.countDown()
        val chat = TaskDetailViewModel("task").also { detail = it }
        awaitCondition { !chat.state.value.loading && chat.state.value.error != null }
        assertEquals("消息暂时不可用", chat.state.value.error)
        chat.refresh()
        awaitCondition { chat.state.value.task?.id == "task" && !chat.state.value.loading }
        assertNull(chat.state.value.error)
        assertEquals(2, detailReads.get())
    }

    @Test
    fun delayedFailureDoesNotOverwriteTheNewerDetail() {
        nextMessagesError = 502
        val chat = TaskDetailViewModel("task").also { detail = it }
        awaitCondition { blockedMessages.count == 0L }
        val originalJobs = requireNotNull(chat.viewModelScope.coroutineContext[Job]).children.toList()
        chat.refresh()
        awaitCondition { chat.state.value.task?.id == "task" && detailReads.get() == 2 }
        releaseMessages.countDown()
        awaitCondition { originalJobs.any { it.isCompleted } }
        assertNull(chat.state.value.error)
        assertEquals("running", chat.state.value.task?.status)
    }

    @Test
    fun cancelledReadCannotRenewOldDeviceAccessOrIssueAnotherRequest() = runBlocking {
        nextMessagesError = 401
        val renews = AtomicInteger()
        val api = FluxApi(ConnectionConfig(base, "fixture")) {
            renews.incrementAndGet()
            "fresh"
        }
        val read = async(Dispatchers.IO) { api.listMessages("task", limit = 60) }
        try {
            assertTrue(blockedMessages.await(4, TimeUnit.SECONDS))
            read.cancel()
            // 服务器仍未发回响应时，客户端就应结束读取。
            withTimeout(4_000) { read.join() }
        } finally {
            releaseMessages.countDown()
        }
        assertTrue(read.isCancelled)
        assertEquals(0, renews.get())
        assertEquals(1, server.requestCount)
    }

    @Test
    fun chatButtonsSubmitOnlyTheCurrentDecisionOnce() {
        decisionPending = true
        val chat = TaskDetailViewModel("task").also { detail = it }
        awaitCondition { chat.state.value.task?.currentDecisionId() == "now" }
        chat.chooseDecision("previous", "允许", reject = false)
        awaitCondition { chat.state.value.notice == "审批已更新，请核对最新请求" }
        assertEquals(0, decisions.get())
        chat.chooseDecision("now", "允许", reject = false)
        chat.chooseDecision("now", null, reject = true)
        assertEquals("decision", chat.state.value.busyAction)
        awaitCondition { decisions.get() >= 1 }
        decisionGate.countDown()
        awaitCondition { chat.state.value.busyAction == null && chat.state.value.task?.status == "running" }
        assertEquals("已提交你的选择", chat.state.value.notice)
        assertEquals(1, decisions.get())
    }

    @Test
    fun unrelatedReceiptOnTheSameTaskCannotLookLikeAnApproval() {
        decisionPending = true
        receiptId = "unrelated"
        decisionGate.countDown()
        val chat = TaskDetailViewModel("task").also { detail = it }
        awaitCondition { chat.state.value.task?.currentDecisionId() == "now" }
        chat.chooseDecision("now", "允许", reject = false)
        awaitCondition { chat.state.value.busyAction == null && detailReads.get() >= 2 }
        assertEquals("审批回执与当前请求不符，请刷新后核对", chat.state.value.notice)
        assertEquals("now", chat.state.value.task?.currentDecisionId())
        assertEquals(1, decisions.get())
    }

    @Test
    fun agentFailureAllowsRetryWithoutReloadingTasks() {
        agentError = 502
        agentGate.countDown()
        start()
        awaitCondition { vm.state.value.conversationsLoaded && vm.state.value.agentsError != null }
        assertEquals("task", vm.state.value.tasks.single().id)
        assertFalse(vm.state.value.agentsLoading)
        assertNull(vm.state.value.conversationsError)
        agentError = 0
        vm.refreshAgents()
        vm.refreshAgents()
        awaitCondition { vm.state.value.agents.size == 1 }
        assertEquals(2, agentRequests.get())
        assertEquals(1, taskRequests.get())
        assertEquals("Agent A", V2Registry.agents.single().name)
        assertNull(vm.state.value.agentsError)
    }

    @Test
    fun agentPickerSurvivesTaskFailureAndTaskOnlyRetryRecomputesRunningCounts() {
        failTasks = true
        agentGate.countDown()
        start()
        awaitCondition { vm.state.value.conversationsError != null && vm.state.value.agents.size == 1 }
        assertEquals(0, vm.state.value.agents.single().running)
        assertNull(vm.state.value.agentsError)
        assertFalse(vm.state.value.refreshing)
        failTasks = false
        vm.refreshTasks()
        awaitCondition { vm.state.value.conversationsLoaded }
        assertNull(vm.state.value.conversationsError)
        assertEquals(1, V2Registry.agents.single().running)
        assertEquals(1, vm.state.value.agents.single().running)
        assertEquals(2, taskRequests.get())
        assertEquals(1, agentRequests.get())
        assertEquals(0, dshRequests.get())
    }

    @Test
    fun sameWorkspaceCanRecoverFromAnOutageButARejectionClearsAllSelectors() {
        agentGate.countDown()
        start()
        awaitCondition { vm.state.value.agents.size == 1 && vm.state.value.conversationsLoaded }
        agentError = 502
        vm.refreshAgents()
        awaitCondition { agentRequests.get() == 2 && !vm.state.value.agentsLoading }
        assertNotNull(vm.state.value.agentsError)
        assertEquals("Agent A", V2Registry.agents.single().name)
        agentError = 403
        vm.refreshAgents()
        awaitCondition { agentRequests.get() == 3 && !vm.state.value.agentsLoading }
        assertNotNull(vm.state.value.agentsError)
        assertTrue(V2Registry.agents.isEmpty())
        assertTrue(V2Registry.models.isEmpty())
        assertTrue(V2Registry.agentModels.isEmpty())
        assertTrue(V2Registry.devices.isEmpty())
        assertTrue(vm.state.value.agents.isEmpty())
        assertEquals("task", vm.state.value.tasks.single().id)
    }
}
