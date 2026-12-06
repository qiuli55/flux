package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Test

class TaskHandoffWireTest {
    private fun response(data: String) = MockResponse()
        .setBody("""{"success":true,"data":$data}""")
        .setHeader("Content-Type", "application/json")

    @Test
    fun `new task only sends the scoped reference and user input`() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(response("""
                {"schema_version":2,"package":{"schema_version":2,"task_id":"task-a","source_revision":"rev-a"},"source_ref":"scope-a","preview":"Original evidence"}
            """.trimIndent()))
            server.enqueue(response("""{"id":"task-b"}"""))

            val api = FluxApi(ConnectionConfig(baseUrl = server.url("/").toString().trimEnd('/')))
            val handoff = api.createTaskHandoff("task-a")
            assertEquals("Original evidence", handoff.preview)
            assertEquals("rev-a", handoff.contextPackage?.sourceRevision)
            val created = api.createTask(" Retry assertions ", null, "auto", sourceRef = handoff.sourceRef)
            assertEquals("task-b", created.id)
            assertEquals("/api/v1/tasks/task-a/handoff", server.takeRequest().path)
            val request = server.takeRequest()
            assertEquals("/api/v1/tasks", request.path)
            val body = Json.parseToJsonElement(request.body.readUtf8()).jsonObject
            assertEquals("Retry assertions", body.getValue("description").jsonPrimitive.content)
            assertEquals("scope-a", body.getValue("source_ref").jsonPrimitive.content)
            assertEquals("false", body.getValue("start").jsonPrimitive.content)
            assertFalse("summary" in body)
            assertFalse("summary_from" in body)
            assertFalse("preview" in body)
        }
    }

    @Test
    fun `legacy handoff response requires upgrade`() {
        MockWebServer().use { server ->
            server.enqueue(response("""{"summary":"Old narrative","from_task_id":"task-a"}"""))
            val api = FluxApi(ConnectionConfig(baseUrl = server.url("/").toString().trimEnd('/')))
            val error = assertThrows(FluxApiException::class.java) {
                runBlocking { api.createTaskHandoff("task-a") }
            }
            assertEquals("context_upgrade_required", error.code)
            assertEquals(1, server.requestCount)
        }
    }
}
