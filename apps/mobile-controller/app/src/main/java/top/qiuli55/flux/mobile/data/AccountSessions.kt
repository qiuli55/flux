package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

internal const val SESSION_EXPIRED_MESSAGE = "Flux 登录已过期，请重新登录"

internal const val LOGOUT_UNCONFIRMED = "已退出本机，未能确认云端会话已撤销。请在账号安全页检查登录设备。"

internal class AccountSessionExpired : Exception(SESSION_EXPIRED_MESSAGE)

/** Coordinates renewal across the account pages and requests sent through the device relay. */
internal class AccountSessions(
    private val mutex: Mutex,
    private val read: suspend () -> AccountSession?,
    private val save: suspend (AccountSession, AccountSession) -> Boolean,
    private val expire: suspend (AccountSession) -> Unit,
    private val refresh: suspend (AccountSession) -> AccountSession,
    private val checkAccess: suspend (AccountSession) -> Unit,
) {
    suspend fun current(rejectedToken: String? = null): AccountSession? = mutex.withLock {
        val previous = read() ?: return@withLock null
        if (rejectedToken != null && previous.accessToken != rejectedToken) return@withLock previous
        if (rejectedToken == null && !previous.isExpiringSoon) return@withLock previous

        if (previous.refreshToken.isBlank()) {
            if (rejectedToken != null) verifyAccess(previous)
            return@withLock previous
        }

        val fresh = try {
            refresh(previous)
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: Exception) {
            // An early refresh failure does not establish that the access token is unusable.
            if (rejectedToken == null) return@withLock previous
            if (failure !is CloudApiException || failure.httpStatus != 401) throw failure
            // A relay can reject a request even while the account service accepts the bearer.
            verifyAccess(previous)
            return@withLock previous
        }

        val updated = previous.copy(
            accessToken = fresh.accessToken,
            refreshToken = fresh.refreshToken.ifBlank { previous.refreshToken },
            expiresAtEpochSec = fresh.expiresAtEpochSec,
        )
        if (!save(previous, updated)) throw AccountSessionExpired()
        updated
    }

    /** Wait for any rotation, detach exactly that session, then make one bounded network call. */
    suspend fun signOut(
        clearLocal: suspend (AccountSession?) -> Unit,
        revoke: suspend (AccountSession) -> Unit,
    ): Boolean {
        val previous = mutex.withLock {
            val current = read()
            clearLocal(current)
            current
        } ?: return true
        if (previous.refreshToken.isBlank()) return false
        return try {
            revoke(previous)
            true
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            false
        }
    }

    private suspend fun verifyAccess(session: AccountSession) {
        try {
            checkAccess(session)
        } catch (failure: CloudApiException) {
            if (failure.httpStatus != 401) throw failure
            expire(session)
            throw AccountSessionExpired()
        }
    }

    suspend fun <T> authorized(call: suspend (AccountSession) -> T): T {
        val session = current() ?: throw AccountSessionExpired()
        return try {
            call(session)
        } catch (failure: CloudApiException) {
            if (failure.httpStatus != 401) throw failure
            val renewed = current(rejectedToken = session.accessToken) ?: throw AccountSessionExpired()
            if (renewed.cloudUrl != session.cloudUrl || renewed.username != session.username) {
                throw AccountSessionExpired()
            }
            if (renewed.accessToken == session.accessToken) throw accountAuthorizationFailed()
            try {
                call(renewed)
            } catch (retryFailure: CloudApiException) {
                if (retryFailure.httpStatus == 401) throw accountAuthorizationFailed()
                throw retryFailure
            }
        }
    }

    private fun accountAuthorizationFailed() =
        CloudApiException("account_authorization_failed", "账号云暂时无法完成这项授权，请稍后重试")
}
