package top.qiuli55.flux.mobile.core.common

import org.junit.Assert.assertEquals
import org.junit.Test

class FluxErrorTest {

    @Test
    fun `4xx 明确拒绝的写操作可以安全重试`() {
        val errors = listOf(
            FluxError.InvalidRequest(),
            FluxError.Unauthenticated(),
            FluxError.PermissionDenied(),
            FluxError.NotFound(),
            FluxError.Conflict(),
            FluxError.Validation(),
            FluxError.RateLimited(),
        )

        errors.forEach { error ->
            assertEquals(error.code, WriteSafety.SAFE_TO_RETRY, error.writeSafety)
        }
    }

    @Test
    fun `不确定是否写入的失败进入待核对`() {
        val errors = listOf(
            FluxError.Network(),
            FluxError.Timeout(),
            FluxError.ProviderUnavailable(),
            FluxError.ServiceUnavailable(),
            FluxError.Server(),
            FluxError.InvalidResponse(),
            FluxError.EmptyResponse(),
            FluxError.EmptyData(),
            FluxError.Cancelled(),
            FluxError.Unknown(),
        )

        errors.forEach { error ->
            assertEquals(error.code, WriteSafety.NEEDS_RECONCILIATION, error.writeSafety)
        }
    }

    @Test
    fun `保留服务端错误码与 HTTP 状态`() {
        val error = FluxError.Validation(
            issues = listOf(ValidationIssue("description", "不能为空")),
            code = "validation_error",
        )

        assertEquals("validation_error", error.code)
        assertEquals(422, error.httpStatus)
        assertEquals("不能为空", error.issues.single().message)
    }
}
