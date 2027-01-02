package top.qiuli55.flux.mobile.core.network.log

import okhttp3.Headers
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RedactingLogFilterTest {

    private val filter = RedactingLogFilter()

    @Test
    fun `JSON 敏感字段打码且保留普通字段`() {
        val input = """
            {"access_token":"a","refresh_token":"r","user":{"email":"lin@example.com"},
             "password":"p","api_key":"k","content":"你好"}
        """.trimIndent()

        val output = filter.redactJson(input)

        assertFalse(output.contains("\"a\""))
        assertFalse(output.contains("\"r\""))
        assertFalse(output.contains("\"p\""))
        assertFalse(output.contains("\"k\""))
        assertTrue(output.contains("lin@example.com"))
        assertTrue(output.contains("你好"))
    }

    @Test
    fun `嵌套数组中的敏感字段也打码`() {
        val output = filter.redactJson(
            """{"items":[{"token":"secret-token","name":"可见"}],"state":"oauth-state"}""",
        )

        assertFalse(output.contains("secret-token"))
        assertFalse(output.contains("oauth-state"))
        assertTrue(output.contains("可见"))
    }

    @Test
    fun `非法 JSON 退回正则脱敏`() {
        val output = filter.redactJson("""{"password":"hunter2","keep":"visible"""")

        assertFalse(output.contains("hunter2"))
        assertTrue(output.contains("visible"))
    }

    @Test
    fun `请求头打码`() {
        val headers = Headers.Builder()
            .add("Authorization", "Bearer abc.def.ghi")
            .add("X-Api-Key", "key-123")
            .add("Set-Cookie", "sid=1")
            .add("Accept", "application/json")
            .build()

        val redacted = filter.redactHeaders(headers)

        assertEquals("Bearer ***", redacted["Authorization"])
        assertEquals("***", redacted["X-Api-Key"])
        assertEquals("***", redacted["Set-Cookie"])
        assertEquals("application/json", redacted["Accept"])
    }

    @Test
    fun `URL 查询参数打码`() {
        val output = filter.filter(
            "GET https://flux.example.com/api/auth/exchange?code=abc123&access_token=t0k&limit=20",
        )

        assertFalse(output.contains("abc123"))
        assertFalse(output.contains("t0k"))
        assertTrue(output.contains("limit=20"))
    }

    @Test
    fun `表单与 Bearer 令牌打码`() {
        val output = filter.filter("password=hunter2 token=xyz Bearer abc.def")

        assertFalse(output.contains("hunter2"))
        assertFalse(output.contains("xyz"))
        assertFalse(output.contains("abc.def"))
    }

    @Test
    fun `普通文本不被误伤`() {
        val line = "GET /api/v1/tasks -> 200 X-Request-Id=3fa85f64-5717-4c2f-b3dd-2c963f66afa6"

        assertEquals(line, filter.filter(line))
    }

    @Test
    fun `字段名大小写与连字符不敏感`() {
        assertTrue(RedactingLogFilter.isSensitiveKey("Authorization"))
        assertTrue(RedactingLogFilter.isSensitiveKey("access-token"))
        assertTrue(RedactingLogFilter.isSensitiveKey("new_password"))
        assertTrue(RedactingLogFilter.isSensitiveKey("client-secret"))
        assertFalse(RedactingLogFilter.isSensitiveKey("model"))
        assertFalse(RedactingLogFilter.isSensitiveKey("key_id"))
    }

    @Test
    fun `数字验证码也会打码`() {
        val output = filter.filter("""{"code":123456,"ok":true}""")

        assertFalse(output.contains("123456"))
        assertTrue(output.contains("true"))
    }

    @Test
    fun `PKCE code_verifier 与 authorization_code 会被打码`() {
        assertTrue(RedactingLogFilter.isSensitiveKey("code_verifier"))
        assertTrue(RedactingLogFilter.isSensitiveKey("code-verifier"))
        assertTrue(RedactingLogFilter.isSensitiveKey("authorization_code"))
        assertTrue(RedactingLogFilter.isSensitiveKey("authorization-code"))

        val jsonOut = filter.redactJson(
            """{"code_verifier":"pkce-secret-val","authorization_code":"auth-code-val","grant_type":"authorization_code"}""",
        )
        assertFalse(jsonOut.contains("pkce-secret-val"))
        assertFalse(jsonOut.contains("auth-code-val"))
        assertTrue(jsonOut.contains("grant_type"))

        val queryOut = filter.filter(
            "POST /oauth/token?code_verifier=pkce123&authorization_code=auth456&scope=read",
        )
        assertFalse(queryOut.contains("pkce123"))
        assertFalse(queryOut.contains("auth456"))
        assertTrue(queryOut.contains("scope=read"))
    }

    @Test
    fun `日志正文中的 code 与 state 子串不被误伤而标准敏感请求头仍打码`() {
        val normalLog = "Task state: running, error status_code: 500, code: E_TIMEOUT"
        assertEquals(normalLog, filter.filter(normalLog))

        val headerLines = "Authorization: Bearer secret.jwt.token\nX-Api-Key: k-999\nAccept: application/json"
        val redacted = filter.filter(headerLines)
        assertFalse(redacted.contains("secret.jwt.token"))
        assertFalse(redacted.contains("k-999"))
        assertTrue(redacted.contains("Authorization: Bearer ***"))
        assertTrue(redacted.contains("X-Api-Key: ***"))
        assertTrue(redacted.contains("Accept: application/json"))
    }
}
