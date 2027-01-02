package top.qiuli55.flux.mobile.core.database

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import top.qiuli55.flux.mobile.core.database.entity.ConversationEntity

class ConversationDaoTest : DatabaseTestBase() {

    private fun conversation(
        id: String,
        deviceId: String = "d1",
        updatedAt: Long = 0,
        deleted: Boolean = false,
    ) = ConversationEntity(
        taskId = id,
        deviceId = deviceId,
        origin = "chat",
        title = "对话 $id",
        description = "",
        status = "running",
        liveness = null,
        stateVersion = null,
        runId = null,
        runStatus = null,
        lastProgressAt = null,
        executionJson = null,
        pendingExecutionJson = null,
        lastMessagePreview = null,
        createdAt = 0,
        updatedAt = updatedAt,
        fetchedAt = 0,
        stateCheckFailedAt = null,
        deletedLocally = deleted,
    )

    @Test
    fun `按设备读取并按更新时间倒序`() = runBlocking {
        val dao = database.conversationDao()
        dao.upsert(conversation("old", updatedAt = 10))
        dao.upsert(conversation("new", updatedAt = 20))
        dao.upsert(conversation("other-device", deviceId = "d2", updatedAt = 30))

        val list = dao.observeByDevice("d1").firstValue()

        assertEquals(listOf("new", "old"), list.map { it.taskId })
    }

    @Test
    fun `本地删除标记隐藏对话`() = runBlocking {
        val dao = database.conversationDao()
        dao.upsert(conversation("t1", updatedAt = 10))
        dao.setDeletedLocally("t1", deleted = true, updatedAt = 11)

        assertEquals(emptyList<String>(), dao.observeByDevice("d1").firstValue().map { it.taskId })
    }

    @Test
    fun `物理删除后读不到`() = runBlocking {
        val dao = database.conversationDao()
        dao.upsert(conversation("t1"))
        dao.deleteById("t1")

        assertNull(dao.getById("t1"))
    }
}
