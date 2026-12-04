package top.qiuli55.flux.mobile.core.model

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class QueuedTaskTest {

    @Test
    fun `队列项保留未知状态原值`() {
        val task = QueuedTask(
            queueId = "q1",
            kind = Known.Value(QueuedTaskKind.SEND_MESSAGE),
            state = Known.Unknown("paused_by_account_service"),
            taskId = "t1",
            title = "你好",
            clientMessageId = ClientMessageId("c1"),
            createdAt = Instant.EPOCH,
            updatedAt = Instant.EPOCH,
        )

        assertEquals(QueuedTaskKind.SEND_MESSAGE, task.kind.valueOrNull())
        assertEquals("paused_by_account_service", task.state.unknownRawOrNull())
        assertEquals(ClientMessageId("c1"), task.clientMessageId)
    }

    @Test
    fun `入队请求默认不带任务与载荷`() {
        val request = QueuedTaskRequest(
            kind = QueuedTaskKind.NEW_THREAD,
            title = "新对话",
        )
        assertEquals(null, request.taskId)
        assertEquals(null, request.payloadJson)
        assertEquals(null, request.clientMessageId)
    }
}
