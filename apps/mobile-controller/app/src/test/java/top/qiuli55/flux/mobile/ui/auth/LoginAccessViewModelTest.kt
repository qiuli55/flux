package top.qiuli55.flux.mobile.ui.auth

import android.os.Looper
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.IOException
import java.time.Duration
import kotlin.coroutines.Continuation
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlin.coroutines.suspendCoroutine
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.CloudAuthApi
import top.qiuli55.flux.mobile.data.MailStatus

/**
 * 登录页注册 / 找回密码的状态机（JVM / Robolectric）。
 *
 * 用假的 [CloudAuthApi] 验证：注册成功会写会话并直接登录、重置密码不写会话、
 * 发信冷却与密码本地预检。网络与真机流程不在这里覆盖。
 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33])
class LoginAccessViewModelTest {

    /**
     * 不可取消的门闩：模拟「网络请求已经发出、Job.cancel 也拦不住返回」的竞态，
     * 用来验证 ViewModel 的代际检查本身（而不只是依赖协程取消）。
     */
    private class Gate {
        private var continuation: Continuation<Unit>? = null
        private var completed = false
        private var failure: Exception? = null

        suspend fun await() = suspendCoroutine<Unit> { cont ->
            synchronized(this) {
                when {
                    completed -> {
                        val error = failure
                        if (error != null) cont.resumeWithException(error) else cont.resume(Unit)
                    }
                    else -> continuation = cont
                }
            }
        }

        fun resume() = synchronized(this) {
            completed = true
            continuation?.resume(Unit)
            continuation = null
        }

        fun fail(error: Exception) = synchronized(this) {
            completed = true
            failure = error
            continuation?.resumeWithException(error)
            continuation = null
        }
    }

    private class FakeCloudAuth(
        var mailEnabled: Boolean = true,
        var mailFails: Boolean = false,
        var registrationEnabled: Boolean = true,
    ) : CloudAuthApi {
        val session = AccountSession(
            accessToken = "access",
            refreshToken = "refresh",
            username = "newuser",
        )
        var registerCalls = 0
        var lastEmail: String? = null
        var lastUsername: String? = null
        var lastCode: String? = null
        var resetCalls = 0
        var lastResetEmail: String? = null
        var lastResetCode: String? = null
        val sentCodes = mutableListOf<String>()

        var registerCodeGate: Gate? = null
        var forgotCodeGate: Gate? = null
        var registerGate: Gate? = null
        var resetGate: Gate? = null
        var registerCodeFailure: Exception? = null
        var forgotCodeFailure: Exception? = null
        var registerFailure: Exception? = null
        var resetFailure: Exception? = null

        /** 按调用次序排队的发信探测结果；未配置时回退到 [mailEnabled] / [mailFails]。 */
        class MailProbe(
            val gate: Gate? = null,
            val enabled: Boolean = true,
            val failure: Exception? = null,
        )

        val mailProbes = mutableListOf<MailProbe>()

        override fun oauthStartUrl(
            provider: String,
            redirect: String,
            codeChallenge: String,
        ): String = "https://cloud.test/oauth"

        override suspend fun login(identifier: String, password: String): AccountSession = session

        override suspend fun exchange(code: String, codeVerifier: String): AccountSession = session

        override suspend fun mailStatus(): MailStatus {
            val probe = if (mailProbes.isNotEmpty()) mailProbes.removeAt(0) else null
            if (probe != null) {
                probe.gate?.await()
                probe.failure?.let { throw it }
                return MailStatus(probe.enabled, registrationEnabled)
            }
            if (mailFails) throw IOException("mail status probe failed")
            return MailStatus(mailEnabled, registrationEnabled)
        }

        override suspend fun sendRegisterCode(email: String) {
            registerCodeGate?.await()
            registerCodeFailure?.let { throw it }
            sentCodes += email
        }

        override suspend fun register(
            email: String,
            username: String,
            password: String,
            code: String?,
        ): AccountSession {
            registerGate?.await()
            registerFailure?.let { throw it }
            registerCalls += 1
            lastEmail = email
            lastUsername = username
            lastCode = code
            return session.copy(username = username)
        }

        override suspend fun forgotPassword(email: String) {
            forgotCodeGate?.await()
            forgotCodeFailure?.let { throw it }
            sentCodes += email
        }

        override suspend fun resetPassword(
            email: String,
            code: String,
            newPassword: String,
        ): String {
            resetGate?.await()
            resetFailure?.let { throw it }
            resetCalls += 1
            lastResetEmail = email
            lastResetCode = code
            return """{"message":"ok"}"""
        }
    }

    @Test
    fun closedRegistrationKeepsPasswordRecoveryAndRejectsStaleActions() {
        val cloud = FakeCloudAuth()
        val vm = LoginViewModel(cloud) { error("unexpected sign-in") }
        shadowOf(Looper.getMainLooper()).idle()
        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")
        vm.onRegisterUsernameChange("newuser")
        vm.onRegisterPasswordChange("password123")
        vm.onRegisterCodeChange("123456")
        cloud.registrationEnabled = false
        vm.retryMailStatus()
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.mailEnabled)
        assertFalse(vm.state.value.registrationEnabled)
        assertNull(vm.state.value.sheet)
        vm.openRegister()
        vm.sendRegisterCode()
        vm.submitRegister { error("unexpected sign-in") }
        shadowOf(Looper.getMainLooper()).idle()
        assertNull(vm.state.value.sheet)
        assertEquals(0, cloud.registerCalls)
        assertTrue(cloud.sentCodes.isEmpty())
        vm.openForgot()
        assertEquals(AccountAccessSheet.FORGOT, vm.state.value.sheet)
    }

    @Test
    fun `register with mail disabled skips the code and signs in`() {
        val cloud = FakeCloudAuth(mailEnabled = false)
        val saved = mutableListOf<AccountSession>()
        val vm = LoginViewModel(cloud) { saved += it }
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")
        vm.onRegisterUsernameChange("newuser")
        vm.onRegisterPasswordChange("password123")

        var signedIn: AccountSession? = null
        vm.submitRegister { signedIn = it }
        shadowOf(Looper.getMainLooper()).idle()

        assertEquals(1, cloud.registerCalls)
        assertEquals("new@example.com", cloud.lastEmail)
        assertNull(cloud.lastCode)
        assertEquals(1, saved.size)
        assertEquals("access", saved.single().accessToken)
        assertNotNull(signedIn)
        assertNull(vm.state.value.sheet)
    }

    @Test
    fun `register with mail enabled requires a code`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")
        vm.onRegisterUsernameChange("newuser")
        vm.onRegisterPasswordChange("password123")

        vm.submitRegister {}
        shadowOf(Looper.getMainLooper()).idle()

        assertEquals(0, cloud.registerCalls)
        assertEquals("请输入邮箱验证码", vm.state.value.register.error)
    }

    @Test
    fun `send register code starts a local cooldown`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val vm = LoginViewModel(cloud) {}
        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")

        vm.sendRegisterCode()
        shadowOf(Looper.getMainLooper()).idle()

        assertEquals(listOf("new@example.com"), cloud.sentCodes)
        assertEquals(LoginViewModel.CODE_COOLDOWN_SEC, vm.state.value.register.cooldownSec)
        vm.dismissAccessSheet()
    }

    @Test
    fun `reset password returns to login without writing a session`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val saved = mutableListOf<AccountSession>()
        val vm = LoginViewModel(cloud) { saved += it }
        shadowOf(Looper.getMainLooper()).idle()

        vm.openForgot()
        vm.onForgotEmailChange("user@example.com")
        vm.onForgotCodeChange("123456")
        vm.onForgotPasswordChange("newpass123")

        vm.submitForgotReset()
        shadowOf(Looper.getMainLooper()).idle()

        assertEquals(1, cloud.resetCalls)
        assertEquals("user@example.com", cloud.lastResetEmail)
        assertTrue(saved.isEmpty())
        assertNull(vm.state.value.sheet)
        assertEquals("密码已重置，请使用新密码登录", vm.state.value.notice)
        assertEquals("user@example.com", vm.state.value.identifier)
    }

    @Test
    fun `password precheck rejects weak and self referential passwords`() {
        assertEquals("密码至少 8 位", validateNewPassword("a1", "", ""))
        assertEquals(
            "密码需要同时包含字母和数字",
            validateNewPassword("password", "user@example.com", "someone"),
        )
        assertEquals(
            "密码不能和邮箱相同",
            validateNewPassword("abc12345@example.com", "abc12345@example.com", "someone"),
        )
        assertEquals(
            "密码不能和邮箱前缀相同",
            validateNewPassword("abc12345", "abc12345@example.com", "someone"),
        )
        assertEquals(
            "密码不能和用户名相同",
            validateNewPassword("username1", "user@example.com", "username1"),
        )
        assertNull(validateNewPassword("password123", "user@example.com", "someone"))
    }

    @Test
    fun `email precheck accepts plain addresses only`() {
        assertTrue(isEmail("user@example.com"))
        assertTrue(!isEmail("user"))
        assertTrue(!isEmail("@example.com"))
        assertTrue(!isEmail("user@"))
    }

    // ------------------------------------------------------- 发码 / 提交竞态

    @Test
    fun `late register code success does not pollute a reopened form`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.registerCodeGate = gate
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("old@example.com")
        vm.sendRegisterCode()
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.register.sendingCode)

        vm.dismissAccessSheet()
        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")

        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        val form = vm.state.value.register
        assertEquals("new@example.com", form.email)
        assertEquals(0, form.cooldownSec)
        assertFalse(form.sendingCode)
        assertNull(form.error)
    }

    @Test
    fun `late register code failure does not write into a reopened form`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.registerCodeGate = gate
        cloud.registerCodeFailure = IOException("旧请求失败")
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("old@example.com")
        vm.sendRegisterCode()
        shadowOf(Looper.getMainLooper()).idle()

        vm.dismissAccessSheet()
        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")

        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        val form = vm.state.value.register
        assertEquals("new@example.com", form.email)
        assertEquals(0, form.cooldownSec)
        assertFalse(form.sendingCode)
        assertNull(form.error)
    }

    @Test
    fun `late forgot code success does not pollute a reopened form`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.forgotCodeGate = gate
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openForgot()
        vm.onForgotEmailChange("old@example.com")
        vm.sendForgotCode()
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.forgot.sendingCode)

        vm.dismissAccessSheet()
        vm.openForgot()
        vm.onForgotEmailChange("new@example.com")

        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        val form = vm.state.value.forgot
        assertEquals("new@example.com", form.email)
        assertEquals(0, form.cooldownSec)
        assertFalse(form.sendingCode)
        assertNull(form.error)
    }

    @Test
    fun `late forgot code failure does not write into a reopened form`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.forgotCodeGate = gate
        cloud.forgotCodeFailure = IOException("旧请求失败")
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openForgot()
        vm.onForgotEmailChange("old@example.com")
        vm.sendForgotCode()
        shadowOf(Looper.getMainLooper()).idle()

        vm.dismissAccessSheet()
        vm.openForgot()
        vm.onForgotEmailChange("new@example.com")

        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        val form = vm.state.value.forgot
        assertEquals("new@example.com", form.email)
        assertEquals(0, form.cooldownSec)
        assertFalse(form.sendingCode)
        assertNull(form.error)
    }

    @Test
    fun `old cooldown tick does not write into a reopened form`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("old@example.com")
        vm.sendRegisterCode()
        shadowOf(Looper.getMainLooper()).idle()
        assertEquals(LoginViewModel.CODE_COOLDOWN_SEC, vm.state.value.register.cooldownSec)

        vm.dismissAccessSheet()
        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")

        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(2))

        val form = vm.state.value.register
        assertEquals("new@example.com", form.email)
        assertEquals(0, form.cooldownSec)
    }

    @Test
    fun `late register submit success does not sign in or write a session`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.registerGate = gate
        val saved = mutableListOf<AccountSession>()
        val vm = LoginViewModel(cloud) { saved += it }
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("old@example.com")
        vm.onRegisterUsernameChange("olduser")
        vm.onRegisterPasswordChange("password123")
        vm.onRegisterCodeChange("123456")

        var signedIn: AccountSession? = null
        vm.submitRegister { signedIn = it }
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.busy)

        vm.dismissAccessSheet()
        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")

        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        assertTrue(saved.isEmpty())
        assertNull(signedIn)
        assertFalse(vm.state.value.busy)
        assertEquals("new@example.com", vm.state.value.register.email)
        assertNull(vm.state.value.register.error)
    }

    @Test
    fun `late register submit failure does not write into a reopened form`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.registerGate = gate
        cloud.registerFailure = IOException("旧提交失败")
        val saved = mutableListOf<AccountSession>()
        val vm = LoginViewModel(cloud) { saved += it }
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("old@example.com")
        vm.onRegisterUsernameChange("olduser")
        vm.onRegisterPasswordChange("password123")
        vm.onRegisterCodeChange("123456")

        vm.submitRegister {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.dismissAccessSheet()
        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")

        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        assertTrue(saved.isEmpty())
        assertEquals("new@example.com", vm.state.value.register.email)
        assertNull(vm.state.value.register.error)
        assertFalse(vm.state.value.busy)
    }

    // ------------------------------------------------------- 发信探测失败

    @Test
    fun `mail probe failure is not treated as mail disabled and can be retried`() {
        val cloud = FakeCloudAuth(mailEnabled = true, mailFails = true)
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        assertTrue(vm.state.value.mailChecked)
        assertTrue(vm.state.value.mailProbeFailed)
        assertFalse(vm.state.value.mailEnabled)

        // 失败态不提供忘记密码
        vm.openForgot()
        assertNull(vm.state.value.sheet)

        cloud.mailFails = false
        vm.retryMailStatus()
        shadowOf(Looper.getMainLooper()).idle()

        assertFalse(vm.state.value.mailProbeFailed)
        assertTrue(vm.state.value.mailEnabled)
        vm.openForgot()
        assertEquals(AccountAccessSheet.FORGOT, vm.state.value.sheet)
    }

    @Test
    fun `register submit waits for a successful mail probe`() {
        val cloud = FakeCloudAuth(mailEnabled = false, mailFails = true)
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")
        vm.onRegisterUsernameChange("newuser")
        vm.onRegisterPasswordChange("password123")

        vm.submitRegister {}
        shadowOf(Looper.getMainLooper()).idle()

        // 探测失败时不能走「邮件服务未开启」的无验证码注册
        assertEquals(0, cloud.registerCalls)
        assertEquals(LoginViewModel.MAIL_PROBE_FAILED_HINT, vm.state.value.register.error)
        assertEquals(AccountAccessSheet.REGISTER, vm.state.value.sheet)
    }

    // ------------------------------------------------------- 找回密码提交竞态

    @Test
    fun `late reset password success does not touch the reopened form or login state`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.resetGate = gate
        val saved = mutableListOf<AccountSession>()
        val vm = LoginViewModel(cloud) { saved += it }
        shadowOf(Looper.getMainLooper()).idle()

        vm.openForgot()
        vm.onForgotEmailChange("old@example.com")
        vm.onForgotCodeChange("123456")
        vm.onForgotPasswordChange("newpass123")
        vm.submitForgotReset()
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.forgot.submitting)

        vm.dismissAccessSheet()
        vm.openForgot()
        vm.onForgotEmailChange("new@example.com")

        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        val form = vm.state.value.forgot
        assertEquals("new@example.com", form.email)
        assertFalse(form.submitting)
        assertEquals(0, form.cooldownSec)
        assertNull(form.error)
        // 迟到的成功不得写回新表单、不得给新邮箱写「已重置」提示、不得改登录标识。
        assertNull(vm.state.value.notice)
        assertEquals("", vm.state.value.identifier)
        assertEquals(AccountAccessSheet.FORGOT, vm.state.value.sheet)
        assertTrue(saved.isEmpty())
    }

    @Test
    fun `late reset password failure does not write into the reopened form`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.resetGate = gate
        cloud.resetFailure = IOException("旧重置失败")
        val saved = mutableListOf<AccountSession>()
        val vm = LoginViewModel(cloud) { saved += it }
        shadowOf(Looper.getMainLooper()).idle()

        vm.openForgot()
        vm.onForgotEmailChange("old@example.com")
        vm.onForgotCodeChange("123456")
        vm.onForgotPasswordChange("newpass123")
        vm.submitForgotReset()
        shadowOf(Looper.getMainLooper()).idle()

        vm.dismissAccessSheet()
        vm.openForgot()
        vm.onForgotEmailChange("new@example.com")

        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        val form = vm.state.value.forgot
        assertEquals("new@example.com", form.email)
        assertFalse(form.submitting)
        assertEquals(0, form.cooldownSec)
        assertNull(form.error)
        assertNull(vm.state.value.notice)
        assertEquals("", vm.state.value.identifier)
        assertTrue(saved.isEmpty())
    }

    // ------------------------------------------------------- 注册 ↔ 找回交叉切换

    @Test
    fun `opening forgot cancels an in flight register code send`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.registerCodeGate = gate
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("old@example.com")
        vm.sendRegisterCode()
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.register.sendingCode)

        vm.openForgot()
        vm.onForgotEmailChange("reset@example.com")
        assertEquals(AccountAccessSheet.FORGOT, vm.state.value.sheet)

        // 旧注册发码成功返回，但代际已变，只能被丢弃。
        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        val forgot = vm.state.value.forgot
        assertEquals("reset@example.com", forgot.email)
        assertFalse(forgot.sendingCode)
        assertEquals(0, forgot.cooldownSec)
        assertNull(forgot.error)

        val register = vm.state.value.register
        assertEquals("", register.email)
        assertFalse(register.sendingCode)
        assertEquals(0, register.cooldownSec)
        assertNull(register.error)
    }

    @Test
    fun `opening register cancels an in flight forgot code send`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val gate = Gate()
        cloud.forgotCodeGate = gate
        cloud.forgotCodeFailure = IOException("旧找回发码失败")
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()

        vm.openForgot()
        vm.onForgotEmailChange("old@example.com")
        vm.sendForgotCode()
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.forgot.sendingCode)

        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")
        assertEquals(AccountAccessSheet.REGISTER, vm.state.value.sheet)

        // 旧找回发码失败返回，但代际已变，注册表单不得出现它的错误 / 冷却。
        gate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        val register = vm.state.value.register
        assertEquals("new@example.com", register.email)
        assertFalse(register.sendingCode)
        assertEquals(0, register.cooldownSec)
        assertNull(register.error)

        val forgot = vm.state.value.forgot
        assertEquals("", forgot.email)
        assertFalse(forgot.sendingCode)
        assertEquals(0, forgot.cooldownSec)
        assertNull(forgot.error)
    }

    // ------------------------------------------------------- 发信探测重试代际

    @Test
    fun `late mail probe failure is discarded after retry succeeds`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val oldGate = Gate()
        // init 里的第一次探测挂起，稍后才以失败返回。
        cloud.mailProbes += FakeCloudAuth.MailProbe(
            gate = oldGate,
            failure = IOException("旧探测失败"),
        )
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()
        assertFalse(vm.state.value.mailChecked)

        vm.retryMailStatus()
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.mailChecked)
        assertTrue(vm.state.value.mailEnabled)
        assertFalse(vm.state.value.mailProbeFailed)

        oldGate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        // 旧探测的迟到失败必须按代际丢弃，不能覆盖新结果。
        assertTrue(vm.state.value.mailChecked)
        assertTrue(vm.state.value.mailEnabled)
        assertFalse(vm.state.value.mailProbeFailed)
    }

    @Test
    fun `late mail probe success is discarded after retry fails`() {
        val cloud = FakeCloudAuth(mailEnabled = true, mailFails = true)
        val oldGate = Gate()
        cloud.mailProbes += FakeCloudAuth.MailProbe(gate = oldGate, enabled = true)
        val vm = LoginViewModel(cloud) {}
        shadowOf(Looper.getMainLooper()).idle()
        assertFalse(vm.state.value.mailChecked)

        vm.retryMailStatus()
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(vm.state.value.mailProbeFailed)
        assertFalse(vm.state.value.mailEnabled)

        oldGate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        // 旧探测的迟到成功同样必须丢弃，失败态保持到下一次重试。
        assertTrue(vm.state.value.mailChecked)
        assertTrue(vm.state.value.mailProbeFailed)
        assertFalse(vm.state.value.mailEnabled)
    }

    // ------------------------------------------------------- saveAccount 期间的关闭 / 切换

    @Test
    fun `closing the sheet while the session is being saved still signs in`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val saveGate = Gate()
        val saved = mutableListOf<AccountSession>()
        val vm = LoginViewModel(cloud) { session ->
            saveGate.await()
            saved += session
        }
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")
        vm.onRegisterUsernameChange("newuser")
        vm.onRegisterPasswordChange("password123")
        vm.onRegisterCodeChange("123456")

        var signedIn: AccountSession? = null
        vm.submitRegister { signedIn = it }
        shadowOf(Looper.getMainLooper()).idle()
        // register() 已返回，协程正卡在 saveAccount 里。
        assertTrue(saved.isEmpty())
        assertNull(signedIn)
        assertTrue(vm.state.value.busy)

        vm.dismissAccessSheet()
        assertNull(vm.state.value.sheet)
        assertFalse(vm.state.value.busy)

        saveGate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        // 一旦开始写会话，登录回调与界面收口必须一起发生。
        assertEquals(1, saved.size)
        assertNotNull(signedIn)
        assertNull(vm.state.value.sheet)
        assertFalse(vm.state.value.busy)
    }

    @Test
    fun `switching the sheet while the session is being saved still signs in`() {
        val cloud = FakeCloudAuth(mailEnabled = true)
        val saveGate = Gate()
        val saved = mutableListOf<AccountSession>()
        val vm = LoginViewModel(cloud) { session ->
            saveGate.await()
            saved += session
        }
        shadowOf(Looper.getMainLooper()).idle()

        vm.openRegister()
        vm.onRegisterEmailChange("new@example.com")
        vm.onRegisterUsernameChange("newuser")
        vm.onRegisterPasswordChange("password123")
        vm.onRegisterCodeChange("123456")

        var signedIn: AccountSession? = null
        vm.submitRegister { signedIn = it }
        shadowOf(Looper.getMainLooper()).idle()
        assertTrue(saved.isEmpty())

        vm.openForgot()
        assertEquals(AccountAccessSheet.FORGOT, vm.state.value.sheet)

        saveGate.resume()
        shadowOf(Looper.getMainLooper()).idle()

        assertEquals(1, saved.size)
        assertNotNull(signedIn)
        assertNull(vm.state.value.sheet)
        assertFalse(vm.state.value.busy)
    }
}
