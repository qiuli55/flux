package top.qiuli55.flux.mobile.core.database

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Test
import top.qiuli55.flux.mobile.core.database.entity.PendingOperationEntity

class PendingOperationDaoTest : DatabaseTestBase() {

    private fun operation(
        id: String,
        kind: String,
        state: String,
        createdAt: Long = 0,
        updatedAt: Long = 0,
    ) = PendingOperationEntity(
        operationId = id,
        kind = kind,
        targetKey = "task:t1",
        state = state,
        requestJson = "{}",
        resultJson = null,
        errorCode = null,
        errorMessage = null,
        attempts = 0,
        createdAt = createdAt,
        updatedAt = updatedAt,
        dependsOn = null,
    )

    @Test
    fun `待发送查询只包含消息类且未完成的操作`() = runBlocking {
        val dao = database.pendingOperationDao()
        dao.upsert(operation("send", "send_message", "queued", createdAt = 1))
        dao.upsert(operation("create", "create_task", "blocked", createdAt = 2))
        dao.upsert(operation("done", "send_message", "succeeded", createdAt = 3))
        dao.upsert(operation("rename", "rename_task", "queued", createdAt = 4))

        val list = dao.observePendingMessages().firstValue()

        assertEquals(listOf("send", "create"), list.map { it.operationId })
    }

    @Test
    fun `启动时 in_flight 改为 unknown`() = runBlocking {
        val dao = database.pendingOperationDao()
        dao.upsert(operation("inflight", "send_message", "in_flight", createdAt = 1))

        dao.markInFlightUnknown(updatedAt = 100)

        assertEquals("unknown", dao.getById("inflight")?.state)
    }

    @Test
    fun `更新状态与尝试次数`() = runBlocking {
        val dao = database.pendingOperationDao()
        dao.upsert(operation("op", "send_message", "queued"))

        dao.updateState("op", "in_flight", updatedAt = 10)
        dao.incrementAttempts("op", updatedAt = 11)

        val stored = dao.getById("op")
        assertEquals("in_flight", stored?.state)
        assertEquals(1, stored?.attempts)
        assertEquals(11L, stored?.updatedAt)
    }

    @Test
    fun `只删除保留期已过的成功与取消项`() = runBlocking {
        val dao = database.pendingOperationDao()
        dao.upsert(operation("old-success", "send_message", "succeeded", updatedAt = 10))
        dao.upsert(operation("new-success", "send_message", "succeeded", updatedAt = 100))
        dao.upsert(operation("failed", "send_message", "failed", updatedAt = 10))

        dao.deleteFinishedBefore(cutoff = 50)

        assertEquals(null, dao.getById("old-success"))
        assertEquals("succeeded", dao.getById("new-success")?.state)
        assertEquals("failed", dao.getById("failed")?.state)
    }
}
