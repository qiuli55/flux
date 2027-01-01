package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okio.Buffer
import okio.blackholeSink
import okio.buffer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.AttachmentBody
import top.qiuli55.flux.mobile.data.ConnectionConfig
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.data.InvalidAttachment
import top.qiuli55.flux.mobile.data.UploadedAttachment
import java.io.InputStream

class DraftIntakeAttachmentTest {
    private val file = UploadedAttachment(id = "qa", name = "周报.txt", size = 4)
    private val plain = "text/plain".toMediaType()

    @Test fun staleTicketCannotPopulateAnotherDraftReportOrUnlockItsUpload() {
        var current = false
        val received = mutableListOf<UploadedAttachment>()
        val errors = mutableListOf<String>()
        val slot = DraftUploads()
        fun start() = slot.begin({ current }, { received.add(it) }, { errors.add(it) })
        assertNull(start())
        current = true
        val first = checkNotNull(start())
        assertNull(start())
        first.accept(file)
        current = false
        first.error("old")
        first.accept(file)
        first.finish()
        current = true
        val next = checkNotNull(start())
        first.finish()
        first.error("old")
        first.accept(file)
        assertTrue(slot.busy)
        assertTrue(next.active())
        slot.leave()
        next.accept(file)
        next.error("old")
        assertFalse(next.active())
        assertFalse(slot.busy)
        assertNull(start())
        assertEquals(listOf(file), received)
        assertTrue(errors.isEmpty())
    }

    @Test fun verifiesTheActualProviderStreamAndServerReceiptEvenWithoutSize() {
        for (size in listOf(-1L, 4L)) {
            var opened = 0
            val body = AttachmentBody(plain, size) { opened++; "Flux".byteInputStream() }
            assertTrue(body.isOneShot())
            assertFalse(body.accepts(file))
            assertEquals(size, body.contentLength())
            val out = Buffer()
            body.writeTo(out)
            assertEquals("Flux", out.readUtf8())
            assertEquals(1, opened)
            assertTrue(body.accepts(file))
            assertFalse(body.accepts(file.copy(id = " ")))
            assertFalse(body.accepts(file.copy(size = 3)))
        }
    }

    @Test fun rejectsTruncationEmptyAndChangingFilesWithoutAReceipt() {
        for ((size, data) in listOf(-1L to "", 5L to "Flux", 3L to "Flux", 0L to "Flux")) {
            val body = AttachmentBody(plain, size) { data.byteInputStream() }
            assertTrue(runCatching { body.writeTo(Buffer()) }.exceptionOrNull() is InvalidAttachment)
            assertNull(body.written)
        }
        val unresponsive = AttachmentBody(plain, -1) {
            object : InputStream() {
                override fun read() = error("unexpected fallback")
                override fun read(b: ByteArray, off: Int, len: Int) = 0
            }
        }
        assertTrue(runCatching { unresponsive.writeTo(Buffer()) }.exceptionOrNull() is InvalidAttachment)
    }

    @Test fun unknownLengthStopsAtTheBoundaryWithoutOpeningTwiceOrBufferingWholeFile() {
        val limit = UploadedAttachment.MAX_BYTES
        for (extra in 0L..1L) {
            var remaining = limit + extra
            var closed = 0
            val body = AttachmentBody(plain, -1) {
                object : InputStream() {
                    override fun read() = error("unexpected single-byte read")
                    override fun close() { closed++ }
                    override fun read(b: ByteArray, off: Int, len: Int): Int {
                        if (remaining == 0L) return -1
                        val count = minOf(remaining, len.toLong()).toInt()
                        remaining -= count
                        return count
                    }
                }
            }
            val failure = runCatching { blackholeSink().buffer().use { body.writeTo(it) } }.exceptionOrNull()
            assertEquals(1, closed)
            if (extra == 0L) {
                assertNull(failure)
                assertTrue(body.accepts(file.copy(size = limit)))
            } else {
                assertTrue(failure is InvalidAttachment)
                assertNull(body.written)
            }
        }
    }
}

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [33])
class DraftIntakeAttachmentHttpTest {
    @Test fun cloudDocumentIsStreamedOnceAndOnlyAValidReceiptCanEnterTheComposer() {
        MockWebServer().use { server ->
            server.start()
            val api = FluxApi(ConnectionConfig(server.url("/").toString(), "fixture"))
            fun send(input: () -> InputStream) = runBlocking {
                api.uploadAttachment("工作 云盘.txt", "text/plain", -1L, input)
            }
            fun receipt(id: String, size: Long) = MockResponse().setBody(
                """{"success":true,"data":{"id":"$id","size":$size,"name":"工作 云盘.txt","mime":"text/plain"}}""",
            )
            server.enqueue(receipt("ok", 4))
            server.enqueue(receipt("", 4))
            server.enqueue(receipt("short", 3))
            server.enqueue(MockResponse().setResponseCode(503).setHeader("Retry-After", "0"))
            server.enqueue(receipt("repeated", 4))
            var opened = 0
            val stream = { opened++; "Flux".byteInputStream() }
            assertEquals("ok", send(stream).id)
            val first = server.takeRequest()
            assertEquals("Flux", first.body.readUtf8())
            assertEquals("工作 云盘.txt", first.requestUrl?.queryParameter("name"))
            repeat(2) {
                val error = runCatching { send(stream) }.exceptionOrNull() as FluxApiException
                assertEquals("invalid_receipt", error.code)
            }
            assertTrue(runCatching { send(stream) }.exceptionOrNull() is FluxApiException)
            assertEquals(4, opened)
            assertEquals(4, server.requestCount)
            val failure = runCatching {
                send { throw SecurityException("content://private.example/document/secret") }
            }.exceptionOrNull() as FluxApiException
            assertEquals("attachment_unreadable", failure.code)
            assertFalse(failure.message.contains("secret"))
        }
    }
}
