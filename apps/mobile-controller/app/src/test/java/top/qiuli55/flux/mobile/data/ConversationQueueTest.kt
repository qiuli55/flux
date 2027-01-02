package top.qiuli55.flux.mobile.data

import java.net.InetAddress
import java.net.ServerSocket
import kotlin.concurrent.thread
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ConversationQueueTest {
    @Test
    fun realClientRequestsAndOldNodeFallback() = runBlocking {
        val requests = mutableListOf<String>()
        ServerSocket(0, 5, InetAddress.getByName("127.0.0.1")).use { server ->
            val worker = thread(isDaemon = true) {
                repeat(5) { n ->
                    server.accept().use { socket ->
                        socket.soTimeout = 5000
                        val stream = socket.getInputStream()
                        val head = StringBuilder()
                        while (!head.endsWith("\r\n\r\n")) {
                            val byte = stream.read()
                            check(byte >= 0)
                            head.append(byte.toChar())
                        }
                        val length = Regex("Content-Length: (\\d+)", RegexOption.IGNORE_CASE)
                            .find(head)?.groupValues?.get(1)?.toInt() ?: 0
                        requests.add(head.lines().first() + " " + stream.readNBytes(length).decodeToString())
                        val status = if (n == 0) "404 Not Found" else "200 OK"
                        val body = """{"success":true,"code":"ok","message":"","data":{"supported":true,"items":[]}}"""
                        socket.getOutputStream().write(
                            "HTTP/1.1 $status\r\nConnection: close\r\nContent-Length: ${body.length}\r\n\r\n$body".toByteArray(),
                        )
                    }
                }
            }
            val api = FluxApi(ConnectionConfig("http://127.0.0.1:${server.localPort}", "test"))
            assertFalse(runCatching { api.pending("t") }.getOrDefault(ConversationQueue()).supported)
            assertTrue(api.pending("t").supported)
            api.enqueue("t", "C", listOf("file"), "key", "soft_priority")
            api.withdraw("t", 42)
            api.resumeQueue("t")
            worker.join(5000)
        }
        assertEquals(5, requests.size)
        assertTrue(requests[2].startsWith("POST /api/v1/tasks/t/pending "))
        assertTrue(requests[2].contains(""""client_message_id":"key""""))
        assertTrue(requests[2].contains(""""mode":"soft_priority""""))
        assertTrue(requests[3].startsWith("DELETE /api/v1/tasks/t/pending/42 "))
        assertTrue(requests[4].startsWith("POST /api/v1/tasks/t/pending/resume "))
    }
}
