package top.qiuli55.flux.mobile.core.network.protocol

import kotlinx.serialization.Serializable
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.core.common.FluxError
import top.qiuli55.flux.mobile.core.common.Outcome

class ApiResponseDecoderTest {

    @Serializable
    private data class ProbeDto(val name: String = "", val count: Int = 0)

    @Test
    fun `解码五段式信封并保留 metadata`() {
        val body = """
            {
              "success": true,
              "code": "ok",
              "message": "",
              "data": {"name": "flux", "count": 2},
              "metadata": {"count": 1, "next_page_token": null},
              "extra": "ignored"
            }
        """.trimIndent()

        val result = ApiResponseDecoder.decode<ProbeDto>(200, body)

        val decoded = (result as Outcome.Success).value
        assertEquals("flux", decoded.data.name)
        assertEquals(2, decoded.data.count)
        assertEquals(1, decoded.metadata["count"]?.toString()?.toInt())
    }

    @Test
    fun `解码非信封接口`() {
        val body = """{"name":"plain","count":3}"""

        val result = ApiResponseDecoder.decode<ProbeDto>(200, body)

        val decoded = (result as Outcome.Success).value
        assertEquals("plain", decoded.data.name)
        assertEquals(3, decoded.data.count)
        assertTrue(decoded.metadata.isEmpty())
    }

    @Test
    fun `HTTP 错误按 04 第 1_5 节映射`() {
        val unauthorized = ApiResponseDecoder.decode<ProbeDto>(401, "")
        assertTrue((unauthorized as Outcome.Failure).error is FluxError.Unauthenticated)

        val validation = ApiResponseDecoder.decode<ProbeDto>(
            422,
            """{"detail":[{"loc":["body","description"],"msg":"不能为空"}]}""",
        )
        val error = (validation as Outcome.Failure).error as FluxError.Validation
        assertEquals("description", error.issues.single().field)
        assertEquals("不能为空", error.issues.single().message)
        assertTrue(error.message.startsWith("请求参数校验失败"))
    }

    @Test
    fun `2xx 但信封 success 为 false 时按错误码映射`() {
        val result = ApiResponseDecoder.decode<ProbeDto>(
            200,
            """{"success":false,"code":"not_found","message":"对话不存在","data":null}""",
        )

        val error = (result as Outcome.Failure).error
        assertTrue(error is FluxError.NotFound)
        assertEquals("对话不存在", error.message)
    }

    @Test
    fun `success 为 true 但缺少 data 是 EmptyData`() {
        val result = ApiResponseDecoder.decode<ProbeDto>(
            200,
            """{"success":true,"code":"ok","message":"","data":null}""",
        )

        assertTrue((result as Outcome.Failure).error is FluxError.EmptyData)
    }

    @Test
    fun `空响应与非法 JSON`() {
        assertTrue(
            (ApiResponseDecoder.decode<ProbeDto>(200, "") as Outcome.Failure)
                .error is FluxError.EmptyResponse,
        )
        assertTrue(
            (ApiResponseDecoder.decode<ProbeDto>(200, "{not-json") as Outcome.Failure)
                .error is FluxError.InvalidResponse,
        )
        assertTrue(
            (ApiResponseDecoder.decode<ProbeDto>(200, """{"count":{"nested":true}}""") as Outcome.Failure)
                .error is FluxError.InvalidResponse,
        )
    }

    @Test
    fun `429 读取 Retry-After`() {
        val result = ApiResponseDecoder.decode<ProbeDto>(429, "", retryAfterHeader = "7")

        val error = (result as Outcome.Failure).error as FluxError.RateLimited
        assertEquals(7L, error.retryAfterSeconds)
    }

    @Test
    fun `信封 data 里的 retry_after_seconds 也能读到`() {
        val result = ApiResponseDecoder.decode<ProbeDto>(
            429,
            """{"success":false,"code":"rate_limited","message":"慢点","data":{"retry_after_seconds":9}}""",
        )

        val error = (result as Outcome.Failure).error as FluxError.RateLimited
        assertEquals(9L, error.retryAfterSeconds)
    }

    @Test
    fun `成功后不再暴露 error`() {
        val result = ApiResponseDecoder.decode<ProbeDto>(200, """{"name":"x"}""")

        assertTrue(result.isSuccess)
        assertNull(result.errorOrNull())
        assertEquals("x", result.getOrNull()?.data?.name)
    }
}
