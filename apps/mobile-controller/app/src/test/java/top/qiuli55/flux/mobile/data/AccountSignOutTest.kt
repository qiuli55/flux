package top.qiuli55.flux.mobile.data

import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.async
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withTimeout
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.Assert.*
import org.junit.Test

class AccountSignOutTest {
    private val old = AccountSession(accessToken = "access-only", refreshToken = "refresh-only")
    private var active: AccountSession? = old

    private fun sessions(refresh: suspend (AccountSession) -> AccountSession = { it }) =
        AccountSessions(
            mutex = Mutex(),
            read = { active },
            save = { previous, updated ->
                if (active != previous) false else {
                    active = updated
                    true
                }
            },
            expire = { fail("logout must not raise a session-expired event") },
            refresh = refresh,
            checkAccess = {},
        )

    @Test fun revocationSendsRefreshOnly() = runBlocking {
        MockWebServer().use { server ->
            server.enqueue(MockResponse().setBody("""{"ok":true}"""))
            CloudApi(server.url("/").toString()).logout(old.refreshToken)
            val request = server.takeRequest()
            assertEquals("POST", request.method)
            assertEquals("/api/auth/logout/token", request.path)
            assertNull(request.getHeader("Authorization"))
            assertEquals("""{"refresh_token":"refresh-only"}""", request.body.readUtf8())
            assertEquals(1, server.requestCount)
        }
    }

    @Test fun ambiguousOrRejectedResponsesNeverCountAsSuccess() = runBlocking {
        for (body in listOf("not json", "{}", """{"ok":"true"}""", """{"ok":false}""", """{"ok":true}""")) {
            MockWebServer().use { server ->
                val status = if (body == """{"ok":true}""") 401 else 200
                server.enqueue(MockResponse().setResponseCode(status).setBody(body))
                val api = CloudApi(server.url("/").toString())
                assertTrue(runCatching { api.logout(old.refreshToken) }.isFailure)
                assertEquals(1, server.requestCount)
            }
        }
    }

    @Test fun disconnectsAndRedirectsDoNotReplayOrLeak() = runBlocking {
        MockWebServer().use { other ->
            other.enqueue(MockResponse().setBody("""{"ok":true}"""))
            for (reply in listOf(
                MockResponse().setResponseCode(307).setHeader("Location", other.url("/redirected")),
                MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST),
                MockResponse().setResponseCode(503).setHeader("Retry-After", "0"),
            )) {
                MockWebServer().use { server ->
                    server.enqueue(reply)
                    server.enqueue(MockResponse().setBody("""{"ok":true}"""))
                    val api = CloudApi(server.url("/").toString())
                    assertTrue(runCatching { api.logout(old.refreshToken) }.isFailure)
                    assertEquals(1, server.requestCount)
                }
            }
            assertEquals(0, other.requestCount)
        }
    }

    @Test fun insecureRemoteAndEmptyTokenAreRejectedBeforeSending() = runBlocking {
        for ((baseUrl, token) in listOf("http://example.invalid/" to "refresh", "https://example.invalid/" to " ")) {
            assertTrue(runCatching { CloudApi(baseUrl).logout(token) }.exceptionOrNull() is IllegalArgumentException)
        }
    }

    @Test fun signOutUsesLatestRotatedSessionAndConcurrentClicksRevokeOnce() = runBlocking {
        withTimeout(5_000) {
            val started = CompletableDeferred<Unit>()
            val release = CompletableDeferred<Unit>()
            val rotated = old.copy(accessToken = "rotated", refreshToken = "refreshed")
            val sessions = sessions {
                started.complete(Unit)
                release.await()
                rotated
            }
            val refresh = async { sessions.current(old.accessToken) }
            started.await()
            val revoked = mutableListOf<AccountSession>()
            val attempts = List(2) {
                async(start = CoroutineStart.UNDISPATCHED) {
                    sessions.signOut(clearLocal = { active = null }, revoke = {
                        assertNull(active)
                        revoked += it
                    })
                }
            }
            release.complete(Unit)
            assertEquals(rotated, refresh.await())
            attempts.forEach { assertTrue(it.await()) }
            assertEquals(listOf(rotated), revoked)
            assertNull(active)
        }
    }

    @Test fun newLoginSurvivesDelayedOfflineFailure() = runBlocking {
        val newer = old.copy(accessToken = "different", refreshToken = "different-refresh")
        val sessions = sessions()
        val confirmed = sessions.signOut(
            clearLocal = { active = null },
            revoke = {
                assertEquals(old, it)
                assertNull(active)
                active = newer
                assertEquals(newer, withTimeout(2_000) { sessions.current() })
                throw IOException("offline")
            },
        )
        assertFalse(confirmed)
        assertEquals(newer, active)
    }

    @Test fun compareAndClearFailureDoesNotRevokeDifferentCredentials() = runBlocking {
        val failure = runCatching {
            sessions().signOut(
                clearLocal = { active = old.copy(username = "new"); check(active == it) },
                revoke = { fail("must not revoke on mismatch") },
            )
        }
        assertTrue(failure.exceptionOrNull() is IllegalStateException)
        assertEquals("new", active?.username)
    }

    @Test fun noSessionClearsManualConnectionAndMissingRefreshIsUnconfirmed() = runBlocking {
        for (session in listOf(null, old.copy(refreshToken = ""))) {
            active = session
            var cleared = false
            val confirmed = sessions().signOut(
                clearLocal = { cleared = true; active = null },
                revoke = { fail("no refresh token") },
            )
            assertTrue(cleared)
            assertEquals(session == null, confirmed)
            assertNull(active)
        }
    }

    @Test fun cancellationPropagatesWithoutRestoringSession() = runBlocking {
        val failure = runCatching {
            sessions().signOut(clearLocal = { active = null }, revoke = { throw CancellationException() })
        }
        assertTrue(failure.exceptionOrNull() is CancellationException)
        assertNull(active)
    }
}
