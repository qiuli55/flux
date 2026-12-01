package top.qiuli55.flux.mobile.core.data.queue

import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.core.database.entity.PendingOperationEntity
import top.qiuli55.flux.mobile.core.model.ClientMessageId
import top.qiuli55.flux.mobile.core.model.Outcome
import top.qiuli55.flux.mobile.core.model.QueuedTaskKind
import top.qiuli55.flux.mobile.core.model.QueuedTaskRequest
import top.qiuli55.flux.mobile.core.model.QueuedTaskState
import top.qiuli55.flux.mobile.core.model.valueOrNull

class LocalQueuedTaskRepositoryTest {

    private val dao = FakePendingOperationDao()
    private var now = 1_000L
    private val repository = LocalQueuedTaskRepository(dao) { now }

    private fun operation(
        id: String,
        kind: String = "send_message",
        state: String = PendingOperationStates.QUEUED,
        createdAt: Long = 0,
        targetKey: String? = "task:t1",
        requestJson: String = """{"text":"你好"}""",
    ) = PendingOperationEntity(
        operationId = id,
        kind = kind,
        targetKey = targetKey,
        state = state,
        requestJson = requestJson,
        resultJson = null,
        errorCode = null,
        errorMessage = null,
        attempts = 0,
        createdAt = createdAt,
        updatedAt = createdAt,
        dependsOn = null,
    )

    @Test
    fun `队列视图映射待发送项并按创建时间排序`() = runBlocking {
        dao.upsert(operation("second", kind = "create_task", createdAt = 20, requestJson = """{"text":"第二"}"""))
        dao.upsert(operation("first", createdAt = 10, requestJson = """{"text":"第一"}"""))

        val tasks = repository.observeQueue().first()

        assertEquals(listOf("first", "second"), tasks.map { it.queueId })
        assertEquals(QueuedTaskKind.SEND_MESSAGE, tasks[0].kind.valueOrNull())
        assertEquals(QueuedTaskKind.NEW_THREAD, tasks[1].kind.valueOrNull())
        assertEquals(QueuedTaskState.QUEUED, tasks[0].state.valueOrNull())
        assertEquals("第一", tasks[0].title)
        assertEquals("t1", tasks[0].taskId)
    }

    @Test
    fun `单条观察返回匹配项或 null`() = runBlocking {
        dao.upsert(operation("op-1"))

        assertEquals("op-1", repository.observe("op-1").first()?.queueId)
        assertNull(repository.observe("missing").first())
    }

    @Test
    fun `标题缺失时回落到 target_key`() = runBlocking {
        dao.upsert(operation("op", requestJson = """{"other":1}"""))

        assertEquals("task:t1", repository.observeQueue().first().single().title)
    }

    @Test
    fun `从 request_json 提取幂等键`() = runBlocking {
        dao.upsert(operation("op", requestJson = """{"text":"hi","client_message_id":"cm-1"}"""))

        assertEquals(
            ClientMessageId("cm-1"),
            repository.observeQueue().first().single().clientMessageId,
        )
    }

    @Test
    fun `取消本地排队项改为 cancelled 并移出队列`() = runBlocking {
        dao.upsert(operation("op", state = PendingOperationStates.QUEUED, createdAt = 5))

        val result = repository.cancel("op")

        assertTrue(result is Outcome.Success)
        assertEquals(PendingOperationStates.CANCELLED, dao.getById("op")?.state)
        assertEquals(now, dao.getById("op")?.updatedAt)
        assertEquals(emptyList<String>(), repository.observeQueue().first().map { it.queueId })
    }

    @Test
    fun `取消 blocked 项也可行`() = runBlocking {
        dao.upsert(operation("op", state = PendingOperationStates.BLOCKED))

        assertTrue(repository.cancel("op") is Outcome.Success)
        assertEquals(PendingOperationStates.CANCELLED, dao.getById("op")?.state)
    }

    @Test
    fun `已被取走的项取消时提示去对话里停止`() = runBlocking {
        dao.upsert(operation("op", state = PendingOperationStates.IN_FLIGHT))

        val result = repository.cancel("op")

        val failure = result as Outcome.Failure
        assertTrue(failure.message.contains("去对话里停止"))
        assertEquals(PendingOperationStates.IN_FLIGHT, dao.getById("op")?.state)
    }

    @Test
    fun `已完成或已失败的项不可取消`() = runBlocking {
        dao.upsert(operation("done", state = PendingOperationStates.SUCCEEDED))
        dao.upsert(operation("failed", state = PendingOperationStates.FAILED))

        assertTrue(repository.cancel("done") is Outcome.Failure)
        assertTrue(repository.cancel("failed") is Outcome.Failure)
    }

    @Test
    fun `取消不存在的项返回失败`() = runBlocking {
        assertTrue(repository.cancel("missing") is Outcome.Failure)
    }

    @Test
    fun `本地实现不接收新的跨设备队列项`() = runBlocking {
        val result = repository.enqueue(
            QueuedTaskRequest(kind = QueuedTaskKind.SEND_MESSAGE, title = "你好"),
        )

        val failure = result as Outcome.Failure
        assertTrue(failure.message.contains("待账号服务方案"))
    }
}
