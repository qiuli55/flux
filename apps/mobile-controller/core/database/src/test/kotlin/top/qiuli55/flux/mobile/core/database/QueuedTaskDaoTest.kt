package top.qiuli55.flux.mobile.core.database

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import top.qiuli55.flux.mobile.core.database.entity.QueuedTaskEntity

class QueuedTaskDaoTest : DatabaseTestBase() {

    private fun task(id: String, createdAt: Long = 0) = QueuedTaskEntity(
        queueId = id,
        kind = "send_message",
        state = "queued",
        taskId = null,
        title = "标题 $id",
        clientMessageId = "c-$id",
        createdAt = createdAt,
        updatedAt = createdAt,
    )

    @Test
    fun `镜像按创建时间排序并可读取单条`() = runBlocking {
        val dao = database.queuedTaskDao()
        dao.upsertAll(listOf(task("b", 2), task("a", 1)))

        assertEquals(listOf("a", "b"), dao.observeAll().firstValue().map { it.queueId })
        assertEquals("标题 a", dao.getById("a")?.title)
    }

    @Test
    fun `删除单条与清空`() = runBlocking {
        val dao = database.queuedTaskDao()
        dao.upsertAll(listOf(task("a", 1), task("b", 2)))

        dao.deleteById("a")
        assertNull(dao.getById("a"))

        dao.clear()
        assertEquals(emptyList<QueuedTaskEntity>(), dao.observeAll().firstValue())
    }
}
