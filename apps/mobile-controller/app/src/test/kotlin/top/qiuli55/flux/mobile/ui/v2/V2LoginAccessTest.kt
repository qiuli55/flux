package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.unit.Density
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.IOException
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.CloudAuthApi
import top.qiuli55.flux.mobile.data.MailStatus
import top.qiuli55.flux.mobile.ui.auth.LoginViewModel

/**
 * V2 登录页：按账号云发信能力露出「注册」「忘记密码」。
 *
 * 只锁入口是否出现与注册面板能打开；真正的注册 / 重置流程由
 * [top.qiuli55.flux.mobile.ui.auth.LoginAccessViewModelTest] 覆盖。
 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2LoginAccessTest {

    @get:Rule
    val rule = createComposeRule()

    private class FakeCloudAuth(
        private val mailEnabled: Boolean,
        var mailFails: Boolean = false,
        private val registrationEnabled: Boolean = true,
    ) : CloudAuthApi {
        override fun oauthStartUrl(
            provider: String,
            redirect: String,
            codeChallenge: String,
        ): String = "https://cloud.test/oauth"

        override suspend fun login(identifier: String, password: String): AccountSession =
            AccountSession(accessToken = "a", refreshToken = "r")

        override suspend fun exchange(code: String, codeVerifier: String): AccountSession =
            AccountSession(accessToken = "a", refreshToken = "r")

        override suspend fun mailStatus(): MailStatus {
            if (mailFails) throw IOException("mail status probe failed")
            return MailStatus(mailEnabled, registrationEnabled)
        }

        override suspend fun sendRegisterCode(email: String) = Unit

        override suspend fun register(
            email: String,
            username: String,
            password: String,
            code: String?,
        ): AccountSession = AccountSession(accessToken = "a", refreshToken = "r")

        override suspend fun forgotPassword(email: String) = Unit

        override suspend fun resetPassword(
            email: String,
            code: String,
            newPassword: String,
        ): String = ""
    }

    private fun render(
        mailEnabled: Boolean,
        mailFails: Boolean = false,
        registrationEnabled: Boolean = true,
    ): Pair<LoginViewModel, FakeCloudAuth> {
        val cloud = FakeCloudAuth(mailEnabled, mailFails, registrationEnabled)
        val vm = LoginViewModel(cloud) {}
        rule.setContent {
            V2LoginScreen(
                onSignedIn = {},
                onManualConnected = {},
                vm = vm,
            )
        }
        rule.waitForIdle()
        return vm to cloud
    }

    @Test
    fun `license is readable before login even when account cloud is unavailable`() {
        render(mailEnabled = false, mailFails = true)
        rule.onNodeWithText("开源许可").performScrollTo().performClick()
        rule.onNodeWithText("Flux · MIT").performScrollTo().performClick()
        rule.waitUntil(5_000) {
            rule.onAllNodesWithText("Permission is hereby granted", substring = true)
                .fetchSemanticsNodes().isNotEmpty()
        }
        rule.onNodeWithText("AUTHORS OR COPYRIGHT HOLDERS", substring = true).assertExists()
        rule.onNodeWithText("返回").performClick()
        rule.onNodeWithText("关闭").performClick()
        rule.onNodeWithText("开源许可").assertIsDisplayed()
    }

    @Test
    @Config(sdk = [33], qualifiers = "w320dp-h640dp-mdpi")
    fun `license and update can both be opened at large font size on a narrow screen`() {
        var updateOpened = false
        val vm = LoginViewModel(FakeCloudAuth(mailEnabled = false)) {}
        rule.setContent {
            val enlarged = Density(LocalDensity.current.density, fontScale = 2f)
            CompositionLocalProvider(LocalDensity provides enlarged) {
                V2LoginScreen(
                    onSignedIn = {},
                    onManualConnected = {},
                    vm = vm,
                    onCheckUpdate = { updateOpened = true },
                )
            }
        }
        rule.onNodeWithText("检查更新").performScrollTo().assertIsDisplayed().performClick()
        rule.runOnIdle { assertTrue(updateOpened) }
        rule.onNodeWithText("开源许可").performScrollTo().assertIsDisplayed().performClick()
        rule.onNodeWithText("Flux · MIT").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("关闭").performClick()
    }

    @Test
    fun `mail enabled shows register and forgot password entries`() {
        render(mailEnabled = true)

        rule.onNodeWithText("注册").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("忘记密码").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun `mail disabled hides forgot password but keeps register`() {
        render(mailEnabled = false)

        rule.onNodeWithText("注册").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("忘记密码").assertDoesNotExist()
    }

    @Test
    fun `register entry opens the register sheet`() {
        render(mailEnabled = true)

        rule.onNodeWithText("注册").performScrollTo().performClick()
        rule.onNodeWithText("注册并登录").assertIsDisplayed()
    }

    @Test
    fun `mail probe failure says network error and can be retried`() {
        val (vm, cloud) = render(mailEnabled = true, mailFails = true)

        assertTrue(vm.state.value.mailProbeFailed)
        assertFalse(vm.state.value.mailEnabled)
        rule.onNodeWithText(LoginViewModel.MAIL_PROBE_FAILED_HINT)
            .performScrollTo()
            .assertIsDisplayed()
        rule.onNodeWithText("重试").performScrollTo().assertIsDisplayed()
        // 失败态不能提供忘记密码，也不能说成「邮件服务未开启」
        rule.onNodeWithText("忘记密码").assertDoesNotExist()

        cloud.mailFails = false
        rule.onNodeWithText("重试").performScrollTo().performClick()
        rule.waitForIdle()

        assertFalse(vm.state.value.mailProbeFailed)
        assertTrue(vm.state.value.mailEnabled)
        rule.onNodeWithText("忘记密码").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun closedRegistrationKeepsPasswordRecoveryAndIgnoresStaleRegisterIntent() {
        val (vm, _) = render(mailEnabled = true, registrationEnabled = false)
        rule.onNodeWithText("暂未开放邮箱注册").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("注册").assertDoesNotExist()
        rule.onNodeWithText("忘记密码").performScrollTo().assertIsDisplayed()
        rule.runOnIdle { vm.openRegister() }
        rule.onNodeWithText("注册并登录").assertDoesNotExist()
    }

    @Test
    fun staleRegisterIntentOnProbeFailureStillRequiresRetry() {
        val (vm, _) = render(mailEnabled = true, mailFails = true)
        rule.onNodeWithText("注册").assertDoesNotExist()
        rule.runOnIdle { vm.openRegister() }

        rule.onNodeWithText("网络异常，无法确认邮件服务是否开启，请返回重试")
            .assertIsDisplayed()
        rule.onNodeWithText("当前邮件服务未开启，可直接注册").assertDoesNotExist()
    }
}
