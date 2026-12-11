package top.qiuli55.flux.mobile.ui

import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.Artifact
import top.qiuli55.flux.mobile.data.Change
import top.qiuli55.flux.mobile.data.ChangeVerification
import top.qiuli55.flux.mobile.data.ChatSendPreferences
import top.qiuli55.flux.mobile.data.PendingTurnRequest
import top.qiuli55.flux.mobile.data.DesignNode
import top.qiuli55.flux.mobile.data.DraftScope
import top.qiuli55.flux.mobile.data.DraftStore
import top.qiuli55.flux.mobile.data.InMemoryDraftBackend
import top.qiuli55.flux.mobile.data.Task
import top.qiuli55.flux.mobile.data.TaskStreamEvent
import top.qiuli55.flux.mobile.data.UploadedAttachment
import top.qiuli55.flux.mobile.ui.changes.formatChangeOutcome
import top.qiuli55.flux.mobile.ui.changes.formatChangeStatusChip
import top.qiuli55.flux.mobile.ui.tasks.TaskDetailUiState
import top.qiuli55.flux.mobile.ui.tasks.withCancelConfirmed
import top.qiuli55.flux.mobile.ui.tasks.withCancelFailed
import top.qiuli55.flux.mobile.ui.tasks.withCancelStarted
import top.qiuli55.flux.mobile.ui.tasks.withRefreshResult
import top.qiuli55.flux.mobile.ui.v2.StreamUiSnapshot
import top.qiuli55.flux.mobile.ui.v2.TaskStreamReducer
import top.qiuli55.flux.mobile.ui.v2.findNewerCreationForAttachment
import top.qiuli55.flux.mobile.ui.v2.findNodeBreadcrumb
import top.qiuli55.flux.mobile.ui.v2.nearestNeighborGapSummary

class LostAckReliabilityTest {

    @Test
    fun draftStoreReusesPendingRequestIdOnRetryAndGeneratesNewAfterSuccess() {
        val backend = InMemoryDraftBackend()
        var seq = 0
        val store = DraftStore(backend) { "req-${++seq}" }
        val scope = DraftScope("alice", "node-a", DraftScope.NEW_CHAT_TASK)
        val att = listOf(UploadedAttachment(id = "u1", name = "a.txt", size = 12))

        val firstId = store.preparePendingRequestId(scope, "修复登录", att)
        val retryId = store.preparePendingRequestId(scope, "修复登录", att)
        assertEquals("req-1", firstId)
        assertEquals(firstId, retryId)

        // 模拟进程回收重启：同一 backend 新建 DraftStore 仍能恢复原草稿、附件与幂等 ID
        val restoredStore = DraftStore(backend) { "req-${++seq}" }
        val restored = restoredStore.load(scope)
        assertEquals("修复登录", restored.text)
        assertEquals(1, restored.attachments.size)
        assertEquals(firstId, restored.pendingRequestId)
        assertEquals(firstId, restoredStore.preparePendingRequestId(scope, "修复登录", att))

        // 发送成功清空后，用户主动再发相同文字必须生成新 ID
        restoredStore.clear(scope)
        val secondExplicitId = restoredStore.preparePendingRequestId(scope, "修复登录", att)
        assertNotEquals(firstId, secondExplicitId)
    }

    @Test
    fun draftStoreIsolatesDraftsAcrossAccountsAndNodes() {
        val backend = InMemoryDraftBackend()
        val store = DraftStore(backend)
        val aliceNodeA = DraftScope("alice", "node-a", "task-1")
        val bobNodeA = DraftScope("bob", "node-a", "task-1")
        val aliceNodeB = DraftScope("alice", "node-b", "task-1")
        val att = listOf(UploadedAttachment(id = "u9", name = "spec.md", size = 40))

        store.updateDraft(aliceNodeA, "Alice 草稿", att)

        // 切账号或切节点都不能带出 Alice 的草稿与附件
        assertTrue(store.load(bobNodeA).isEmpty)
        assertTrue(store.load(aliceNodeB).isEmpty)

        // 切回原账号/节点仍完整恢复
        val back = store.load(aliceNodeA)
        assertEquals("Alice 草稿", back.text)
        assertEquals(listOf("u9"), back.attachments.map { it.id })
    }

    @Test
    fun queuedTurnKeepsItsOriginalRunAndRevisionAfterProcessRestart() {
        val backend = InMemoryDraftBackend()
        val scope = DraftScope("alice", "node", "task")
        val request = PendingTurnRequest(
            id = "request-id", content = "原消息", attachmentIds = listOf("photo"),
            observedRunId = "original-run",
            preferences = ChatSendPreferences(mode = "interrupt", revision = 7),
            directImages = true,
        )
        val store = DraftStore(backend)
        store.updateDraft(scope, "原消息", listOf(UploadedAttachment(id = "photo", name = "a.png")))
        store.savePendingTurn(scope, request)
        store.updateDraft(scope, "下一条草稿", emptyList())

        val afterRestart = DraftStore(backend)
        assertEquals("下一条草稿", afterRestart.load(scope).text)
        assertEquals(request, afterRestart.load(scope).pendingTurn)
        assertNull(afterRestart.load(scope.copy(accountKey = "bob")).pendingTurn)
        afterRestart.savePendingTurn(scope, null)
        assertNull(afterRestart.load(scope).pendingTurn)
        assertEquals("下一条草稿", afterRestart.load(scope).text)
    }

    @Test
    fun cancelStateMachineRecoversAfterNetworkDrop() {
        val initial = TaskDetailUiState(loading = false, task = Task(id = "t1", status = "running"))

        val stopping = initial.withCancelStarted()
        assertEquals("cancel", stopping.busyAction)
        assertEquals("正在停止", stopping.notice)
        assertFalse(stopping.cancelPendingVerify)

        val failed = stopping.withCancelFailed()
        assertNull(failed.busyAction)
        assertTrue(failed.cancelPendingVerify)
        assertEquals("停止结果待确认", failed.error)

        // 重连回查发现服务端仍在运行：清掉待确认和报错，允许再次点停止
        val stillRunning = failed.withRefreshResult(
            task = Task(id = "t1", status = "running"),
            messages = emptyList(),
            changes = emptyList(),
            contextUsage = null,
            run = null,
            runs = emptyList(),
            stream = StreamUiSnapshot(),
        )
        assertFalse(stillRunning.cancelPendingVerify)
        assertNull(stillRunning.error)
        assertEquals("running", stillRunning.task?.status)

        // 重连回查发现服务端已取消：显示「已停止」
        val serverCancelled = failed.withRefreshResult(
            task = Task(id = "t1", status = "cancelled"),
            messages = emptyList(),
            changes = emptyList(),
            contextUsage = null,
            run = null,
            runs = emptyList(),
            stream = StreamUiSnapshot(),
        )
        assertFalse(serverCancelled.cancelPendingVerify)
        assertEquals("已停止", serverCancelled.notice)

        // 正常确认停止
        val confirmed = stopping.withCancelConfirmed(Task(id = "t1", status = "cancelled"))
        assertNull(confirmed.busyAction)
        assertFalse(confirmed.cancelPendingVerify)
        assertEquals("已停止", confirmed.notice)
    }

    @Test
    fun changeOutcomeDistinguishesApprovedAppliedPassedAndFailedRolledBack() {
        val accepted = Change(id = "c1", status = "accepted")
        assertEquals("已批准" to false, formatChangeOutcome(accepted))
        assertEquals("已批准", formatChangeStatusChip(accepted))

        val appliedPassed = Change(
            id = "c2",
            status = "applied",
            verification = ChangeVerification(status = "passed", exitCode = 0),
        )
        assertEquals("已落盘 · 测试通过" to false, formatChangeOutcome(appliedPassed))
        assertEquals("已落盘 · 测试通过", formatChangeStatusChip(appliedPassed))

        val failedRolledBack = Change(
            id = "c3",
            status = "failed",
            verification = ChangeVerification(status = "failed", exitCode = 1, rollback = "restored"),
        )
        assertEquals("测试失败 · 已回滚" to true, formatChangeOutcome(failedRolledBack))
        assertEquals("测试失败 · 已回滚", formatChangeStatusChip(failedRolledBack))

        // 丢回执后按 changeId 回查：正确把失败并回滚写进 error
        val pendingState = TaskDetailUiState(loading = false, pendingVerifyChangeId = "c3", error = "结果待确认")
        val reconciled = pendingState.withRefreshResult(
            task = Task(id = "t1", status = "completed"),
            messages = emptyList(),
            changes = listOf(failedRolledBack),
            contextUsage = null,
            run = null,
            runs = emptyList(),
            stream = StreamUiSnapshot(),
        )
        assertNull(reconciled.pendingVerifyChangeId)
        assertEquals("测试失败 · 已回滚", reconciled.error)
    }

    @Test
    fun designManualPolishHelpersComputeBreadcrumbGapsAndNewerVersion() {
        val child = DesignNode(id = "img1", type = "image", name = "封面图", x = 0f, y = 0f, w = 100f, h = 80f)
        val c1 = DesignNode(id = "c1", type = "card", name = "卡片1", x = 16f, y = 100f, w = 358f, h = 100f, children = listOf(child))
        val c2 = DesignNode(id = "c2", type = "card", name = "卡片2", x = 16f, y = 216f, w = 358f, h = 100f)
        val c3 = DesignNode(id = "c3", type = "card", name = "卡片3", x = 16f, y = 332f, w = 358f, h = 100f)
        val roots = listOf(c1, c2, c3)

        assertEquals("卡片1 › 封面图", findNodeBreadcrumb(roots, "img1"))
        assertEquals("上 16px · 下 16px", nearestNeighborGapSummary(c2, roots))

        val creations = listOf(Artifact(id = "design:mag-1", type = "design", title = "杂志首页", version = 4))
        val newer = findNewerCreationForAttachment("杂志首页-v3.md", creations)
        assertEquals("design:mag-1", newer?.id)
        assertNull(findNewerCreationForAttachment("杂志首页-v4.md", creations))
    }

    @Test
    fun streamReducerResumesLiveStreamingAfterLeavingToHomeAndReturning() {
        val reducer = TaskStreamReducer()
        reducer.startRun()
        reducer.apply(
            TaskStreamEvent(
                seq = 1,
                type = "assistant_delta",
                data = buildJsonObject { put("text", "正在分析") },
            ),
        )
        val beforeLeave = reducer.flush()
        assertTrue(beforeLeave.liveActive)
        assertEquals("正在分析", beforeLeave.liveText)

        // 切回主页：onDispose 调用 stopStream()，正文保留但 liveActive 暂停
        val paused = reducer.stopStream()
        assertFalse(paused.liveActive)
        assertEquals("正在分析", paused.liveText)

        // 切回对话页：resumeRunning() 立即恢复流式活跃态，后续 delta 无缝续写
        val resumed = reducer.resumeRunning()
        assertTrue(resumed.liveActive)
        assertEquals("正在分析", resumed.liveText)

        reducer.apply(
            TaskStreamEvent(
                seq = 2,
                type = "assistant_delta",
                data = buildJsonObject { put("text", "日志中…") },
            ),
        )
        val afterDelta = reducer.flush()
        assertTrue(afterDelta.liveActive)
        assertEquals("正在分析日志中…", afterDelta.liveText)
    }
}
