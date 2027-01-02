package top.qiuli55.flux.mobile.core.database

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Test
import top.qiuli55.flux.mobile.core.database.entity.MessageEntity

class MessageDaoTest : DatabaseTestBase() {

    private fun message(
        localId: String,
        seq: Int?,
        createdAt: Long,
        taskId: String? = "t1",
        serverId: String? = null,
        clientMessageId: String? = null,
        draftScope: String? = null,
    ) = MessageEntity(
        localId = localId,
        serverId = serverId,
        taskId = taskId,
        draftScope = draftScope,
        seq = seq,
        role = "user",
        kind = "text",
        content = localId,
        payloadJson = null,
        createdAt = createdAt,
        sendState = if (seq == null) "queued" else null,
        clientMessageId = clientMessageId,
        operationId = null,
        executionSnapshotJson = null,
        mergedInto = null,
    )

    @Test
    fun `服务端消息按 seq 排序本地消息排最后`() = runBlocking {
        val dao = database.messageDao()
        dao.upsert(message("local", seq = null, createdAt = 1))
        dao.upsert(message("second", seq = 2, createdAt = 5))
        dao.upsert(message("first", seq = 1, createdAt = 3))

        val list = dao.observeByTask("t1").firstValue()

        assertEquals(listOf("first", "second", "local"), list.map { it.localId })
    }

    @Test
    fun `相同 server_id 重复写入不产生重复行`() = runBlocking {
        val dao = database.messageDao()
        dao.upsert(message("a", seq = 1, createdAt = 1, serverId = "s1"))
        dao.upsert(message("b", seq = 1, createdAt = 1, serverId = "s1"))

        assertEquals(1, dao.getByTask("t1").size)
    }

    @Test
    fun `新对话创建后回填任务 ID`() = runBlocking {
        val dao = database.messageDao()
        dao.upsert(
            message(
                "local",
                seq = null,
                createdAt = 1,
                taskId = null,
                clientMessageId = "c1",
                draftScope = "new_chat",
            ),
        )

        dao.assignDraftToTask("new_chat", "t-new")

        assertEquals("t-new", dao.getById("local")?.taskId)
        assertEquals(null, dao.getById("local")?.draftScope)
    }
}
