package top.qiuli55.flux.mobile.core.network.protocol

import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class KnownEnumSerializerTest {

    @Serializable(with = SampleStatusSerializer::class)
    private sealed interface SampleStatus : KnownEnum {
        data object Ready : SampleStatus {
            override val raw: String = "ready"
        }

        data object Busy : SampleStatus {
            override val raw: String = "busy"
        }

        data class Unknown(override val raw: String) : SampleStatus

        companion object {
            val known: List<SampleStatus> = listOf(Ready, Busy)
        }
    }

    private object SampleStatusSerializer : KSerializer<SampleStatus> by KnownEnumSerializer(
        knownValues = SampleStatus.known,
        unknownFactory = { SampleStatus.Unknown(it) },
        descriptorName = "test.SampleStatus",
    )

    @Serializable
    private data class StatusHolder(
        val status: SampleStatus,
        val optional: SampleStatus? = null,
    )

    @Test
    fun `已知值序列化为原始字符串`() {
        assertEquals(
            "\"ready\"",
            FluxJson.default.encodeToString(SampleStatusSerializer, SampleStatus.Ready),
        )
    }

    @Test
    fun `未知值落入 Unknown 并保留原文`() {
        val decoded = FluxJson.default.decodeFromString(SampleStatusSerializer, "\"paused\"")

        assertEquals(SampleStatus.Unknown("paused"), decoded)
        assertEquals("paused", (decoded as SampleStatus.Unknown).raw)
    }

    @Test
    fun `DTO 字段使用 KnownEnum 序列化器`() {
        val decoded = FluxJson.default.decodeFromString(
            StatusHolder.serializer(),
            """{"status":"paused","extra":1}""",
        )

        assertTrue(decoded.status is SampleStatus.Unknown)
        assertEquals("paused", (decoded.status as SampleStatus.Unknown).raw)
        assertNull(decoded.optional)
    }

    @Test
    fun `序列化时省略 null 字段并写回原始值`() {
        val text = FluxJson.default.encodeToString(
            StatusHolder.serializer(),
            StatusHolder(SampleStatus.Busy),
        )

        assertEquals("""{"status":"busy"}""", text)
    }
}
