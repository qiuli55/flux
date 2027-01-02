package top.qiuli55.flux.mobile.core.network.protocol

import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.core.common.FluxError

class FluxErrorMapperTest {

    private val json = Json

    @Test
    fun `HTTP 状态映射到错误类型`() {
        assertTrue(FluxErrorMapper.fromHttp(400, "") is FluxError.InvalidRequest)
        assertTrue(FluxErrorMapper.fromHttp(401, "") is FluxError.Unauthenticated)
        assertTrue(FluxErrorMapper.fromHttp(403, "") is FluxError.PermissionDenied)
        assertTrue(FluxErrorMapper.fromHttp(404, "") is FluxError.NotFound)
        assertTrue(FluxErrorMapper.fromHttp(409, "") is FluxError.Conflict)
        assertTrue(FluxErrorMapper.fromHttp(422, "") is FluxError.Validation)
        assertTrue(FluxErrorMapper.fromHttp(429, "") is FluxError.RateLimited)
        assertTrue(FluxErrorMapper.fromHttp(502, "") is FluxError.ProviderUnavailable)
        assertTrue(FluxErrorMapper.fromHttp(503, "") is FluxError.ServiceUnavailable)
        assertTrue(FluxErrorMapper.fromHttp(504, "") is FluxError.Timeout)
        assertTrue(FluxErrorMapper.fromHttp(500, "") is FluxError.Server)
        assertTrue(FluxErrorMapper.fromHttp(418, "") is FluxError.Unknown)
    }

    @Test
    fun `保留服务端错误码并按状态给兜底文案`() {
        val error = FluxErrorMapper.fromHttp(
            502,
            """{"success":false,"code":"provider_auth_error","message":"密钥失效"}""",
        )

        assertEquals("provider_auth_error", error.code)
        assertEquals("密钥失效", error.message)
        assertEquals(502, error.httpStatus)
    }

    @Test
    fun `504 保留 provider_timeout 码`() {
        val error = FluxErrorMapper.fromHttp(504, "")

        assertTrue(error is FluxError.Timeout)
        assertEquals("provider_timeout", error.code)
        assertEquals(504, error.httpStatus)
    }

    @Test
    fun `文案解析顺序符合参考实现`() {
        assertEquals(
            "信封消息",
            FluxErrorMapper.readableMessage(
                parse("""{"message":"信封消息","error_description":"x","error":"y"}"""),
            ),
        )
        assertEquals(
            "错误描述",
            FluxErrorMapper.readableMessage(
                parse("""{"error_description":"错误描述","error":"y"}"""),
            ),
        )
        assertEquals(
            "错误",
            FluxErrorMapper.readableMessage(parse("""{"error":"错误"}""")),
        )
        assertEquals(
            "直接原因",
            FluxErrorMapper.readableMessage(parse("""{"detail":"直接原因"}""")),
        )
    }

    @Test
    fun `解析 FastAPI 校验列表`() {
        val root = parse(
            """{"detail":[{"loc":["body","title"],"msg":"必填"},{"loc":["query","limit"],"msg":"超范围"}]}""",
        )

        val issues = FluxErrorMapper.parseValidationIssues(
            (root as kotlinx.serialization.json.JsonObject)["detail"],
        )

        assertEquals(2, issues.size)
        assertEquals("title", issues[0].field)
        assertEquals("必填", issues[0].message)
        assertEquals("limit", issues[1].field)
    }

    @Test
    fun `Retry_After 只接受秒数`() {
        assertEquals(12L, FluxErrorMapper.parseRetryAfterSeconds(" 12 "))
        assertNull(FluxErrorMapper.parseRetryAfterSeconds("-1"))
        assertNull(FluxErrorMapper.parseRetryAfterSeconds("Wed, 21 Oct 2015 07:28:00 GMT"))
        assertNull(FluxErrorMapper.parseRetryAfterSeconds(null))
    }

    @Test
    fun `按错误码反推 2xx 信封失败的状态`() {
        assertTrue(
            FluxErrorMapper.fromEnvelopeFailure("unauthenticated", "", null)
                is FluxError.Unauthenticated,
        )
        assertTrue(
            FluxErrorMapper.fromEnvelopeFailure("validation_error", "", null)
                is FluxError.Validation,
        )
        assertTrue(
            FluxErrorMapper.fromEnvelopeFailure("provider_error", "", null)
                is FluxError.ProviderUnavailable,
        )
    }

    private fun parse(text: String) = json.parseToJsonElement(text)
}
