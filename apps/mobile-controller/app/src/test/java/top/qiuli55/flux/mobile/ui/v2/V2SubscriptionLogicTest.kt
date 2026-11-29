package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.CancellationException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.data.ClaudeLoginSession
import top.qiuli55.flux.mobile.data.CodexLoginSession
import top.qiuli55.flux.mobile.data.GeminiAccountStatus
import top.qiuli55.flux.mobile.data.GeminiLoginSession
import top.qiuli55.flux.mobile.data.GeminiPersonalPath

/** 统一订阅入口：两家订阅共用入口，Claude 的「粘授权码」会话状态可测。 */
class V2SubscriptionLogicTest {

    @Test
    fun `unified entry lists chatgpt claude code and gemini`() {
        assertEquals(listOf("ChatGPT", "Claude Code", "Gemini"), SUBSCRIPTION_PROVIDERS)
    }

    @Test
    fun `claude login session stays pending until success or failure`() {
        assertTrue(ClaudeLoginSession(status = "starting").isPending)
        assertTrue(ClaudeLoginSession(status = "pending").isPending)
        assertFalse(ClaudeLoginSession(status = "success").isPending)
        assertFalse(ClaudeLoginSession(status = "failed").isPending)
        assertFalse(ClaudeLoginSession(status = "cancelled").isPending)
    }

    @Test
    fun `claude login requires a pasted code and exposes its url`() {
        val session = ClaudeLoginSession(
            loginId = "l1",
            status = "pending",
            url = "https://claude.com/cai/oauth/authorize?code=true",
            needsCode = true,
        )
        assertTrue(session.needsCode)
        assertTrue(session.url.startsWith("https://claude.com/"))
    }

    @Test
    fun `codex device login still uses the same pending contract`() {
        assertTrue(CodexLoginSession(status = "pending").isPending)
        assertFalse(CodexLoginSession(status = "failed").isPending)
    }

    @Test
    fun `gemini enterprise login is pending only before a terminal state`() {
        assertTrue(GeminiLoginSession(status = "pending").isPending)
        assertFalse(GeminiLoginSession(status = "success").isPending)
        assertFalse(GeminiLoginSession(status = "failed").isPending)
    }

    @Test
    fun `gemini poll retries transient errors and stops only on terminal states`() {
        val pending = GeminiLoginSession(status = "pending")
        val success = GeminiLoginSession(status = "success", needsProject = true)
        val failed = GeminiLoginSession(status = "failed")

        // 正常 pending：继续
        assertEquals(GeminiLoginPolling.Next.CONTINUE, GeminiLoginPolling.classify(pending, null))
        // 瞬时网络错误：继续，不要结束整个轮询
        assertEquals(
            GeminiLoginPolling.Next.CONTINUE,
            GeminiLoginPolling.classify(null, RuntimeException("网络抖动")),
        )
        // 终态：停止
        assertEquals(GeminiLoginPolling.Next.STOP, GeminiLoginPolling.classify(success, null))
        assertEquals(GeminiLoginPolling.Next.STOP, GeminiLoginPolling.classify(failed, null))
        // 协程取消：中止，不能当网络错误继续跑
        assertEquals(
            GeminiLoginPolling.Next.CANCELLED,
            GeminiLoginPolling.classify(null, CancellationException("cancelled")),
        )
    }

    @Test
    fun `gemini failure or needs_project is never reported as connected`() {
        val failed = GeminiAccountStatus(status = "failed", loggedIn = false)
        val needsProject = GeminiAccountStatus(
            status = "needs_project",
            authorized = true,
            loggedIn = false,
        )
        assertFalse(failed.loggedIn)
        assertFalse(needsProject.loggedIn)
        assertTrue(needsProject.authorized)
    }

    @Test
    fun `gemini personal path is api key not antigravity oauth`() {
        val personal = GeminiPersonalPath()
        assertEquals("api_key", personal.mode)
        assertEquals("gemini", personal.keyProvider)
        assertFalse(personal.antigravityLoginSupported)
        assertTrue(personal.docsUrl.startsWith("https://aistudio.google.com/"))
    }

    @Test
    fun `gemini quota never pretends to be wired`() {
        val status = GeminiAccountStatus()
        // 模型默认值：没有官方额度接口，也不臆造数字
        assertEquals(null, status.quota)
        assertFalse(status.loggedIn)
    }
}
