package top.qiuli55.flux.mobile.data

import okhttp3.MediaType
import okhttp3.RequestBody
import okio.BufferedSink
import java.io.IOException
import java.io.InputStream

/** Some document providers do not know the size until they stream a cloud file.
 * Never reopen the source on a retry or treat a partial read as an attachment. */
internal class AttachmentBody(
    private val type: MediaType,
    private val size: Long,
    private val open: () -> InputStream,
) : RequestBody() {
    var written: Long? = null
        private set

    override fun isOneShot() = true
    override fun contentType(): MediaType = type
    override fun contentLength() = if (size < 0) -1L else size

    override fun writeTo(sink: BufferedSink) {
        if (size > UploadedAttachment.MAX_BYTES) tooLarge()
        open().use { input ->
            val chunk = ByteArray(32 * 1024)
            var total = 0L
            while (true) {
                val count = input.read(chunk)
                if (count == -1) break
                if (count <= 0) unreadable()
                total += count
                if (total > UploadedAttachment.MAX_BYTES) tooLarge()
                if (size >= 0 && total > size) unreadable()
                if (total == size) {
                    // Check EOF before sending the final bytes of a fixed-length body.
                    if (input.read() != -1) unreadable()
                    sink.write(chunk, 0, count)
                    break
                }
                sink.write(chunk, 0, count)
            }
            if (total == 0L || size >= 0 && total != size) unreadable()
            written = total
        }
    }

    fun accepts(receipt: UploadedAttachment): Boolean =
        receipt.id.isNotBlank() && receipt.size > 0L && receipt.size == written

    private fun tooLarge(): Nothing = throw InvalidAttachment("单个附件不能超过 50MB")
    private fun unreadable(): Nothing = throw InvalidAttachment("文件为空或大小已变化，请重新选择")
}

internal class InvalidAttachment(message: String) : IOException(message)
