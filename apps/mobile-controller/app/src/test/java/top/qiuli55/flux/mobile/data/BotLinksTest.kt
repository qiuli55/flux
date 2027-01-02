package top.qiuli55.flux.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Test

class BotLinksTest {
    @Test
    fun parsesFrozenSnakeCaseFields() {
        val target = parseBotLinkTarget("""{"id":"bot-1","alias":"个人助理","verified":true}""")
        assertEquals("bot-1", target.id)
        val task = parseResolvedTask("""{"task_id":"task-1","title":"修复草稿丢失","status":"waiting_user","source_revision":12,"checks":{"passed":2,"total":3}}""")
        assertEquals("task-1", task.taskId)
        assertEquals(12L, task.sourceRevision)
        assertEquals(2, task.checks?.passed)
    }

    @Test
    fun replaysWorkLinkReferenceAcrossColdStartUntilConsumed() {
        FluxWorkLinkBus.consume()
        FluxWorkLinkBus.publishReference("open-ref-cold-start")
        assertEquals("open-ref-cold-start", FluxWorkLinkBus.peek())
        assertEquals("open-ref-cold-start", FluxWorkLinkBus.events.value)
        assertEquals("open-ref-cold-start", FluxWorkLinkBus.consume("open-ref-cold-start"))
        assertEquals(null, FluxWorkLinkBus.peek())
        assertEquals(null, FluxWorkLinkBus.consume())
    }
}
