package top.qiuli55.flux.mobile.data

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** GitHub 回跳分流：统一 HTTPS 回调只刷新；老 code+state 仍走换票。 */
class GitHubLinkBusTest {

    @Test
    fun `status success only refreshes account`() {
        val event = GitHubLinkCode(status = "success")

        assertTrue(event.isRefreshOnly)
        assertFalse(event.requiresTokenExchange)
    }

    @Test
    fun `code and state still exchange token`() {
        val event = GitHubLinkCode(code = "code-123", state = "state-abc")

        assertTrue(event.requiresTokenExchange)
        assertFalse(event.isRefreshOnly)
    }

    @Test
    fun `code and state win even when status is present`() {
        val event = GitHubLinkCode(code = "code-123", state = "state-abc", status = "success")

        assertTrue(event.requiresTokenExchange)
        assertFalse(event.isRefreshOnly)
    }

    @Test
    fun `only success is refresh only`() {
        assertTrue(GitHubLinkCode(status = "success").isRefreshOnly)
        // 大小写与首尾空白可以忽略。
        assertTrue(GitHubLinkCode(status = "  SUCCESS  ").isRefreshOnly)

        for (value in listOf("error", "denied", "foo", "successful", " ", "")) {
            val event = GitHubLinkCode(status = value)
            assertFalse("status=$value should not be refresh only", event.isRefreshOnly)
            assertFalse(event.requiresTokenExchange)
        }
    }
}
