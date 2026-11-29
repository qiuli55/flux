package top.qiuli55.flux.mobile.ui.v2

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * 「账号与安全」入口的纯决策：未登录优先报错，已有在途请求时不重复发起。
 *
 * [V2AppViewModel] 直接依赖 [top.qiuli55.flux.mobile.data.FluxEnv]，引入完整 DI
 * 只为测这一处不划算；把连点防抖的判断抽成纯函数在这里锁住。
 */
class V2AccountSecurityGateTest {

    @Test
    fun `signed out always asks the user to log in first`() {
        assertEquals(
            AccountSecurityStart.SIGN_IN_REQUIRED,
            decideAccountSecurityStart(signedIn = false, inFlight = false),
        )
        assertEquals(
            AccountSecurityStart.SIGN_IN_REQUIRED,
            decideAccountSecurityStart(signedIn = false, inFlight = true),
        )
    }

    @Test
    fun `an in flight request is not started twice`() {
        assertEquals(
            AccountSecurityStart.ALREADY_RUNNING,
            decideAccountSecurityStart(signedIn = true, inFlight = true),
        )
    }

    @Test
    fun `an idle signed in session starts the request`() {
        assertEquals(
            AccountSecurityStart.START,
            decideAccountSecurityStart(signedIn = true, inFlight = false),
        )
    }
}
