package top.qiuli55.flux.mobile.core.database

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import top.qiuli55.flux.mobile.core.database.entity.ComposerDraftEntity

class ComposerDraftDaoTest : DatabaseTestBase() {

    private fun draft(scope: String, text: String, updatedAt: Long = 0) = ComposerDraftEntity(
        scopeKey = scope,
        text = text,
        skillJson = null,
        connectorsJson = null,
        continueTarget = null,
        updatedAt = updatedAt,
    )

    @Test
    fun `草稿按 scope 覆盖写入`() = runBlocking {
        val dao = database.composerDraftDao()
        dao.upsert(draft("new_chat", "第一版"))
        dao.upsert(draft("new_chat", "第二版", updatedAt = 10))

        assertEquals("第二版", dao.get("new_chat")?.text)
        assertEquals(1, dao.count())
    }

    @Test
    fun `删除与全量统计`() = runBlocking {
        val dao = database.composerDraftDao()
        dao.upsert(draft("new_chat", "a"))
        dao.upsert(draft("task:t1", "b"))

        assertEquals(2, dao.count())
        dao.delete("new_chat")

        assertNull(dao.get("new_chat"))
        assertEquals(1, dao.count())
    }
}
