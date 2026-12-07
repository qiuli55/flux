package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import top.qiuli55.flux.mobile.data.Change
import top.qiuli55.flux.mobile.data.ChangeVerification
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.data.Task

class ProposalResultCardsTest {
    private val task = Task(id = "task", projectId = "project")

    @Test
    fun `workspace wire evidence survives decoding and one batch produces one receipt`() {
        val change = Json.decodeFromString<Change>(
            """
            {
              "id": "a", "task_id": "task", "project_id": "project", "file_path": "src/a",
              "status": "failed",
              "verification": {
                "batch_id": "batch", "status": "failed", "rollback": "restored", "exit_code": 1,
                "timed_out": false, "output": "assertion failed", "output_truncated": true
              }
            }
            """.trimIndent(),
        )
        val card = proposalResultCards(task, listOf(change, change.copy(id = "b", filePath = "src/b"))).single()

        assertEquals(ProposalResult.FAILED_RESTORED, card.result)
        assertEquals(2, card.fileCount)
        assertEquals("b", card.repairId)
        assertEquals(1, card.verification?.exitCode)
        assertEquals(true, card.verification?.outputTruncated)
    }

    @Test
    fun `foreign records and newer proposals cannot authorize failure repair`() {
        val failed = change("a", "failed", "restored")
        val wrongTask = failed.copy(id = "foreign", taskId = "other")
        val wrongProject = failed.copy(id = "foreign-project", projectId = null)
        val current = change("b", "pending")

        val card = proposalResultCards(task, listOf(failed, wrongTask, wrongProject, current)).single()

        assertEquals(ProposalResult.FAILED_RESTORED, card.result)
        assertNull(card.repairId)
    }

    @Test
    fun `unknown or incomplete rollback leaves a receipt with no retry action`() {
        val unknown = change("a", "failed")
        val incomplete = change("b", "failed", "incomplete")

        val cards = proposalResultCards(task, listOf(unknown, incomplete))

        assertEquals(listOf(ProposalResult.FAILED, ProposalResult.ROLLBACK_INCOMPLETE), cards.map { it.result })
        cards.forEach { assertNull(it.repairId) }
    }

    @Test
    fun `only applied passing checks count as verified and rollback supersedes old evidence`() {
        val pass = ChangeVerification(status = "passed")
        val pending = change("a", "pending").copy(verification = pass)
        val applied = change("b", "applied").copy(verification = pass)
        val rolledBack = change("c", "rolled_back").copy(verification = pass)

        assertEquals(
            listOf(ProposalResult.VERIFIED, ProposalResult.ROLLED_BACK),
            proposalResultCards(task, listOf(pending, applied, rolledBack)).map { it.result },
        )
    }

    @Test
    fun `repair sends only the continuation reference and ordinary messages keep their original payload`() = runBlocking {
        MockWebServer().use { server ->
            repeat(2) {
                server.enqueue(
                    MockResponse()
                        .setHeader("Content-Type", "application/json")
                        .setBody("""{"success":true,"data":{"task":{"id":"task"},"messages":[]}}"""),
                )
            }
            val api = FluxApi(ConnectionConfig(server.url("/").toString(), ""))
            api.continueTask("task", "", failedChangeId = "change-a")
            api.continueTask("task", "continue", listOf("attachment-a"))

            val repair = server.takeRequest()
            assertEquals("POST", repair.method)
            assertEquals("/api/v1/tasks/task/continue", repair.path)
            assertEquals(
                Json.parseToJsonElement("""{"content":"","failed_change_id":"change-a"}"""),
                Json.parseToJsonElement(repair.body.readUtf8()),
            )
            assertEquals(
                Json.parseToJsonElement("""{"content":"continue","attachment_ids":["attachment-a"]}"""),
                Json.parseToJsonElement(server.takeRequest().body.readUtf8()),
            )
        }
    }

    @Test
    fun `old backend requests an upgrade without submitting a second turn`() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(
                MockResponse().setResponseCode(422)
                    .setHeader("Content-Type", "application/json")
                    .setBody("""{"success":false,"code":"validation_error","message":"消息内容不能为空"}"""),
            )
            val api = FluxApi(ConnectionConfig(server.url("/").toString(), ""))
            val error = runCatching {
                api.continueTask("task", "", failedChangeId = "change-a")
            }.exceptionOrNull() as FluxApiException
            assertEquals("repair_upgrade_required", error.code)
            assertEquals(1, server.requestCount)
        }
    }

    private fun change(id: String, status: String, rollback: String? = null) = Change(
        id = id,
        taskId = task.id,
        projectId = task.projectId,
        filePath = "src/a",
        status = status,
        verification = rollback?.let { ChangeVerification(rollback = it) },
    )
}
