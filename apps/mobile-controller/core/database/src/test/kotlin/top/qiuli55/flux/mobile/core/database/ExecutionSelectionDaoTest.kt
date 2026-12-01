package top.qiuli55.flux.mobile.core.database

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import top.qiuli55.flux.mobile.core.database.entity.ExecutionSelectionEntity

class ExecutionSelectionDaoTest : DatabaseTestBase() {

    @Test
    fun `执行设置按 scope 覆盖并删除`() = runBlocking {
        val dao = database.executionSelectionDao()
        dao.upsert(
            ExecutionSelectionEntity(
                scopeKey = "default:chat",
                agent = "CLAUDE",
                sourceId = null,
                modelId = null,
                thinking = null,
                pendingSubmit = false,
                updatedAt = 1,
            ),
        )
        dao.upsert(
            ExecutionSelectionEntity(
                scopeKey = "default:chat",
                agent = "CODEX",
                sourceId = "account:1",
                modelId = "m1",
                thinking = "high",
                pendingSubmit = true,
                updatedAt = 2,
            ),
        )

        val stored = dao.get("default:chat")
        assertEquals("CODEX", stored?.agent)
        assertEquals("account:1", stored?.sourceId)
        assertEquals(true, stored?.pendingSubmit)

        dao.delete("default:chat")
        assertNull(dao.get("default:chat"))
    }
}
