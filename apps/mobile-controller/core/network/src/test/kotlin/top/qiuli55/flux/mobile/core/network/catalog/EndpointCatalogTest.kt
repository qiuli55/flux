package top.qiuli55.flux.mobile.core.network.catalog

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class EndpointCatalogTest {

    @Test
    fun `端点编号唯一`() {
        val ids = EndpointCatalog.all.map { it.id }

        assertEquals(ids.size, ids.toSet().size)
    }

    @Test
    fun `只有发送消息类端点是 ONCE_AFTER_REFRESH`() {
        val replayable = EndpointCatalog.all
            .filter { it.replay == ReplayPolicy.ONCE_AFTER_REFRESH }

        assertEquals(
            setOf(
                EndpointCatalog.TASK_CREATE.id,
                EndpointCatalog.TASK_SEND_MESSAGE.id,
                EndpointCatalog.TASK_CONTINUE.id,
            ),
            replayable.map { it.id }.toSet(),
        )
        assertTrue(replayable.all { it.method == "POST" })
        assertEquals(
            setOf(
                "/api/v1/tasks",
                "/api/v1/tasks/{task_id}/messages",
                "/api/v1/tasks/{task_id}/continue",
            ),
            replayable.map { it.pathTemplate }.toSet(),
        )
    }

    @Test
    fun `GET 端点使用 GET_ONCE 且其余写请求不自动重放`() {
        EndpointCatalog.all
            .filter { it.status != Status.FORBIDDEN }
            .forEach { endpoint ->
                when {
                    endpoint.method == "GET" ->
                        assertEquals(endpoint.pathTemplate, ReplayPolicy.GET_ONCE, endpoint.replay)
                    endpoint.replay != ReplayPolicy.ONCE_AFTER_REFRESH ->
                        assertEquals(endpoint.pathTemplate, ReplayPolicy.NONE, endpoint.replay)
                }
            }
    }

    @Test
    fun `FORBIDDEN 列表覆盖所有禁止路径前缀`() {
        val forbiddenPaths = EndpointCatalog.all
            .filter { it.status == Status.FORBIDDEN }
            .map { it.pathTemplate }

        EndpointCatalog.forbiddenPrefixes.forEach { prefix ->
            assertTrue(
                "缺少禁止路径 $prefix",
                forbiddenPaths.any { it == prefix || it.startsWith("$prefix/") },
            )
            assertTrue(EndpointCatalog.isForbiddenPath(prefix))
            assertTrue(EndpointCatalog.isForbiddenPath("$prefix/anything"))
        }

        assertFalse(EndpointCatalog.isForbiddenPath("/api/v1/tasks"))
        assertFalse(EndpointCatalog.isForbiddenPath("/api/v1/grouping"))
    }

    @Test
    fun `非 FORBIDDEN 端点不得指向禁止前缀`() {
        val allowed = EndpointCatalog.all.filter { it.status != Status.FORBIDDEN }

        allowed.forEach { endpoint ->
            assertFalse(
                "端点 ${endpoint.pathTemplate} 指向禁止路径",
                EndpointCatalog.isForbiddenPath(endpoint.pathTemplate),
            )
        }
    }

    @Test
    fun `Api 源码不得出现禁止路径`() {
        val apiDir = File("src/main/kotlin/top/qiuli55/flux/mobile/core/network/api")
        if (!apiDir.exists()) return

        val kotlinFiles = apiDir.walkTopDown().filter { it.isFile && it.extension == "kt" }.toList()
        kotlinFiles.forEach { file ->
            val text = file.readText()
            EndpointCatalog.forbiddenPrefixes.forEach { prefix ->
                assertFalse(
                    "${file.path} 出现了禁止路径 $prefix",
                    text.contains("\"$prefix") || text.contains("'$prefix"),
                )
            }
        }
    }

    @Test
    fun `电脑在线状态与排队端点是待账号服务方案的占位`() {
        val placeholders = listOf(
            EndpointCatalog.PRESENCE,
            EndpointCatalog.QUEUE_LIST,
            EndpointCatalog.QUEUE_ENQUEUE,
            EndpointCatalog.QUEUE_CANCEL,
        )

        placeholders.forEach { endpoint ->
            assertEquals(Status.PENDING_ACCOUNT_SERVICE, endpoint.status)
            assertEquals(Source.ACCOUNT_SERVICE, endpoint.source)
            assertNotNull("占位端点需要功能开关：${endpoint.pathTemplate}", endpoint.featureFlag)
        }
        assertEquals("features.computer_presence", EndpointCatalog.PRESENCE.featureFlag)
        assertEquals("features.queued_tasks", EndpointCatalog.QUEUE_LIST.featureFlag)
    }

    @Test
    fun `登记表按来源与状态均有内容`() {
        assertTrue(EndpointCatalog.all.any { it.source == Source.ACCOUNT_SERVICE })
        assertTrue(EndpointCatalog.all.any { it.source == Source.FLUX_BACKEND })
        assertTrue(EndpointCatalog.all.any { it.status == Status.EXISTING })
        assertTrue(EndpointCatalog.all.any { it.status == Status.PENDING_ACCOUNT_SERVICE })
        assertTrue(EndpointCatalog.all.any { it.status == Status.FORBIDDEN })
    }

    @Test
    fun `ENDPOINTS_md 与代码一致`() {
        val file = File("catalog/ENDPOINTS.md")
        assertTrue("找不到 ${file.absolutePath}", file.exists())

        val rows = file.readLines()
            .filter { it.trimStart().startsWith("|") }
            .map { line -> line.trim().trim('|').split('|').map { it.trim() } }
            .filter { cells -> cells.firstOrNull()?.toIntOrNull() != null }

        assertEquals("md 行数与登记表不一致", EndpointCatalog.all.size, rows.size)

        val rowsById = rows.associateBy { it[0].toInt() }
        EndpointCatalog.all.forEach { endpoint ->
            val cells = rowsById[endpoint.id]
            assertNotNull("md 缺少端点 #${endpoint.id}", cells)
            requireNotNull(cells)
            assertEquals("#${endpoint.id} 方法", endpoint.method, cells[1])
            assertEquals("#${endpoint.id} 路径", endpoint.pathTemplate, cells[2])
            assertEquals("#${endpoint.id} 来源", endpoint.source.name, cells[3])
            assertEquals("#${endpoint.id} 状态", endpoint.status.name, cells[4])
            assertEquals("#${endpoint.id} 重放", endpoint.replay.name, cells[5])
            assertEquals("#${endpoint.id} 开关", endpoint.featureFlag ?: "—", cells[6])
        }
    }

    @Test
    fun `路径模板可填充并匹配`() {
        val endpoint = EndpointCatalog.TASK_SEND_MESSAGE

        assertEquals("/api/v1/tasks/t1/messages", endpoint.format("t1"))
        assertTrue(endpoint.matches("POST", "/api/v1/tasks/t1/messages"))
        assertTrue(endpoint.matches("post", "/api/v1/tasks/t1/messages?x=1"))
        assertFalse(endpoint.matches("GET", "/api/v1/tasks/t1/messages"))
        assertFalse(endpoint.matches("POST", "/api/v1/tasks/t1/messages/extra"))
        assertEquals(
            "/api/v1/tasks/t2/messages",
            endpoint.formatNamed(mapOf("task_id" to "t2")),
        )
    }
}
